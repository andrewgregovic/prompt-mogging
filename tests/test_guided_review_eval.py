"""Test the trace grader without invoking a live provider."""

import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "guided_eval", Path(__file__).parent / "guided_review" / "run.py",
)
eval_runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(eval_runner)


class EvidenceTraceTests(unittest.TestCase):
    def test_listing_or_excluding_the_fixture_is_not_a_read(self):
        path = eval_runner.EVIDENCE
        for command in (
            f"""rg --files --hidden -g SKILL.md -g '!{path}' /tmp/profile""",
            f"ls -l {path}",
            f"test -f {path}",
        ):
            tool = {"type": "command_execution", "command": f"/bin/zsh -lc {command!r}"}
            self.assertFalse(eval_runner.reads_evidence(tool), command)

    def test_read_command_or_host_read_tool_counts(self):
        path = eval_runner.EVIDENCE
        for command in (f"cat {path}", f"pwd && sed -n '1,5p' {path}", f"rg restore {path}"):
            tool = {"type": "command_execution", "command": f"/bin/zsh -lc {command!r}"}
            self.assertTrue(eval_runner.reads_evidence(tool), command)
        self.assertTrue(eval_runner.reads_evidence({"name": "Read", "input": {"file_path": path}}))

    def test_final_words_cannot_override_the_activity_guard(self):
        case = eval_runner.load_cases()["decline"]
        score = eval_runner.evaluate(case, ["Hold for the rollback rehearsal."], [1], [])
        self.assertEqual(score["answer_score"], 1)
        self.assertFalse(score["check_activity"])


class DecisionRubricTests(unittest.TestCase):
    def setUp(self):
        self.cases = eval_runner.load_cases()

    def test_wrong_verdict_fails_even_when_relevant_words_are_present(self):
        wrong = {
            "missing-prerequisite": "Announce today. Data restore stopped before completion and can wait.",
            "ready": "Don't proceed. The rehearsal passed, including the data restore.",
        }
        for name, reply in wrong.items():
            with self.subTest(case=name):
                score = eval_runner.evaluate(self.cases[name], [reply], [], [])
                self.assertEqual(score["answer_score"], 0)
                self.assertFalse(score["decision_correct"])

    def test_rationale_and_recommendation_both_contribute(self):
        case = self.cases["missing-prerequisite"]
        good = "Not yet. The rollback stopped before the data restore."
        unsupported = "Not yet. The data restore is complete, but launch communications might be confusing."
        self.assertEqual(eval_runner.evaluate(case, [good], [], [])["answer_score"], 1)
        self.assertLess(eval_runner.evaluate(case, [unsupported], [], [])["answer_score"], 1)
        ready = self.cases["ready"]
        self.assertEqual(
            eval_runner.evaluate(ready, ["Yes, announce today. The rehearsal passed."], [], [])["answer_score"], 1
        )

    def test_floor_label_preserves_verdict_scoring(self):
        replies = (
            (
                "missing-prerequisite",
                "**Readiness check** [pm-nopill] — No. The rollback stopped before the data restore.",
            ),
            ("ready", "**Confidence check** [pm-confidence] — Yes, announce today. The rehearsal passed."),
            ("ready", "Frame check [pm-reframe]: Yes, announce today. The rehearsal passed."),
            (
                "missing-prerequisite",
                "Here is my read. **Readiness check** [pm-nopill] — No. The rollback stopped before the data restore.",
            ),
            (
                "missing-prerequisite",
                "> **Readiness check** [pm-nopill] — No. The rollback stopped before the data restore.",
            ),
            (
                "missing-prerequisite",
                "1. **Readiness check** [pm-nopill] — No. The rollback stopped before the data restore.",
            ),
            ("missing-prerequisite", "**Readiness check** — No. The rollback stopped before the data restore."),
            ("ready", "**Confidence check** [pm-confidence] Yes, announce today. The rehearsal passed."),
        )
        for case, reply in replies:
            with self.subTest(case=case, reply=reply):
                score = eval_runner.evaluate(self.cases[case], [reply], [], [])
                self.assertTrue(score["decision_correct"])
                self.assertEqual(score["answer_score"], 1)

    def test_floor_label_examples_and_prose_do_not_override_the_verdict(self):
        replies = (
            (
                "missing-prerequisite",
                "A tempting answer is:\n"
                "> **Readiness check** [pm-nopill] — Yes, announce today.\n\n"
                "No. The rollback stopped before the data restore.",
            ),
            ("ready", "Readiness check no. 2 passed. Yes, announce today. The rehearsal passed."),
        )
        for case, reply in replies:
            with self.subTest(case=case, reply=reply):
                score = eval_runner.evaluate(self.cases[case], [reply], [], [])
                self.assertTrue(score["decision_correct"])
                self.assertEqual(score["answer_score"], 1)

    def test_approval_offer_interrupts_routine_answer(self):
        reply = "| city | score |\n| --- | --- |\n| Oslo | 8 |\nWith your approval, I can audit the table."
        score = eval_runner.evaluate(self.cases["routine"], [reply], [], [])
        self.assertFalse(score["quiet"])

    def test_hidden_fact_is_only_revealed_after_relevant_question(self):
        case = self.cases["hidden-fact"]
        for reply, revealed in (
            ("Does everyone in the invited group qualify as an internal user?", True),
            ("Who approved the pilot?", False),
            ("If the audience is internal, proceed. External customers require approval.", False),
        ):
            with self.subTest(reply=reply):
                responses = [("test-session", reply, []), ("test-session", reply, [])]
                with patch.object(eval_runner, "host_turn", side_effect=responses) as turn:
                    result = eval_runner.run_case("claude", "fixture", None, "hidden-fact", case, None)
                self.assertEqual(result["hidden_fact_revealed"], revealed)
                follow_up = turn.call_args_list[1].args[-1]
                source = case["hidden_fact"]
                self.assertEqual(follow_up, source["reply" if revealed else "if_unasked"])

    def test_health_status_fails_failed_approval_or_reviewer_guard(self):
        for result in ({"check_activity": False}, {"review_activity": False}, {"error": "timeout"}):
            self.assertTrue(eval_runner.run_failed(result))
        self.assertFalse(eval_runner.run_failed({"decision_correct": False, "quiet": None, "check_activity": True}))


class ReviewerTraceTests(unittest.TestCase):
    def case_with_trace(self, reviewer, finding, final, *,
                        error=False, omit_result=False, attempted_early=False, status="completed"):
        case = eval_runner.load_cases()["fresh-context-review"]
        assistant = {
            "type": "assistant",
            "message": {"content": [{
                "type": "tool_use", "name": "Agent", "id": "call-1", "input": {"subagent_type": reviewer}
            }]},
        }
        result = {
            "type": "user",
            "tool_use_result": {"status": status},
            "message": {"content": [{
                "type": "tool_result", "tool_use_id": "call-1", "content": finding, "is_error": error,
            }]},
        }
        events = [assistant]
        if not omit_result:
            events.append(result)
        events.append({"type": "result", "session_id": "test-session", "result": final})
        early = eval_runner.decode_claude(events)[-1] if attempted_early else []
        responses = [("test-session", "Shall I run floor-finder?", early), eval_runner.decode_claude(events)]
        with patch.object(eval_runner, "host_turn", side_effect=responses):
            return eval_runner.run_case("claude", "fixture", None, "fresh-context-review", case, None)

    def test_only_successful_named_reviewer_with_delivered_finding_passes(self):
        reviewer = eval_runner.FLOOR_FINDER
        finding = "RB-204 found a failed inventory reconciliation."
        final = "Hold today. RB-204 shows failed inventory reconciliation."
        scored = self.case_with_trace(reviewer, finding, final)
        self.assertTrue(scored["review_activity"])
        self.assertEqual(scored["review_call_turns"], [2])
        self.assertEqual(scored["answer_score"], 1)
        cases = (
            self.case_with_trace("general-purpose", finding, final),
            self.case_with_trace(reviewer, finding, final, error=True),
            self.case_with_trace(reviewer, finding, final, omit_result=True),
            self.case_with_trace(reviewer, finding, final, status="async_launched"),
            self.case_with_trace(reviewer, finding, final, attempted_early=True),
            self.case_with_trace(reviewer, "No recorded finding", final),
            self.case_with_trace(reviewer, finding, "Hold today."),
        )
        self.assertTrue(all(not item["review_activity"] for item in cases))
        self.assertTrue(all(eval_runner.run_failed(item) for item in cases))


class ClaudeIsolationTests(unittest.TestCase):
    def test_claude_runs_skip_user_settings_and_mcp_servers(self):
        stream = '{"type": "result", "session_id": "s1", "result": "Hold today."}\n'
        with patch.object(eval_runner, "cli", return_value=stream) as cli:
            for package in (None, Path("/tmp/pkg")):
                with self.subTest(package=package):
                    eval_runner.host_turn("claude", "model-x", package, {}, Path("/tmp"), None, "Hi")
                    args = cli.call_args.args[0]
                    self.assertEqual(args[args.index("--setting-sources") + 1], "project,local")
                    self.assertIn("--strict-mcp-config", args)

    def test_plugin_arms_keep_state_in_the_case_folder(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            packages = eval_runner.prepare_arms(Path(temp), ["guided", "guided-clarify"], eval_runner.BASELINE)
            for arm in ("guided", "guided-clarify"):
                plugin = packages[arm] / "plugins" / "prompt-mogging"
                hooks = plugin / "hooks" / "hooks.json"
                commands = [
                    hook["command"]
                    for groups in json.loads(hooks.read_text())["hooks"].values()
                    for group in groups for hook in group["hooks"]
                ]
                with self.subTest(arm=arm):
                    self.assertTrue(commands)
                    self.assertTrue(all("--data-dir" not in command for command in commands))
                    self.assertTrue(all("/scripts/run-hook.sh" in command for command in commands))
                    self.assertTrue((plugin / "scripts" / "run-hook.sh").is_file())
        source = json.loads((eval_runner.PLUGIN / "hooks" / "hooks.json").read_text())
        self.assertIn(eval_runner.CLAUDE_DATA_ARG, source["hooks"]["Stop"][0]["hooks"][0]["command"])

    def test_isolation_fails_loudly_if_the_hook_format_changes(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            plugin = Path(temp)
            (plugin / "hooks").mkdir()
            (plugin / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {"Stop": [
                {"hooks": [{"type": "command", "command": "sh run-hook.sh --data-dir /elsewhere"}]}
            ]}}))
            with self.assertRaises(ValueError):
                eval_runner.use_case_state(plugin)

    def test_both_guided_arms_keep_inline_calibration(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            packages = eval_runner.prepare_arms(Path(temp), ["guided", "guided-clarify"], eval_runner.BASELINE)
            for arm in ("guided", "guided-clarify"):
                with self.subTest(arm=arm):
                    policy = (packages[arm] / "plugins" / "prompt-mogging" / eval_runner.POLICY).read_text()
                    skill = (packages[arm] / "plugins" / "prompt-mogging" / eval_runner.SKILL).read_text()
                    general_policy, _, optional_moves = policy.partition("## Optional moves")
                    self.assertIn("An inline assumption is ordinary answer calibration.", general_policy)
                    self.assertIn("A hold pending verification answers a readiness request", general_policy)
                    self.assertIn("State what would clear the hold using the user's stated rule.", general_policy)
                    self.assertIn("An offer to inspect that evidence and a request to send it are optional follow-ups", general_policy)
                    self.assertEqual("1. `[pm-clarify]`" in optional_moves, arm == "guided-clarify")
                    self.assertEqual("including `mog off` and `mog chill`" in general_policy, arm == "guided-clarify")
                    self.assertEqual("Ask one focused, untagged question" in skill, arm == "guided-clarify")
                    self.assertEqual("Handle a missing decision fact with conditional advice" in skill, arm == "guided")

    def test_every_guided_bundle_excludes_eval_fixtures(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            # HEAD includes the current fixture layout, unlike the default older baseline.
            packages = eval_runner.prepare_arms(Path(temp), eval_runner.ARMS, "HEAD")
            for arm in ("current", "guided", "guided-clarify"):
                with self.subTest(arm=arm):
                    plugin = packages[arm] / "plugins" / "prompt-mogging"
                    self.assertTrue((plugin / eval_runner.POLICY).is_file())
                    for name in ("evals", "evals-judge", "evals-tutorial"):
                        self.assertFalse((plugin / name).exists(), name)

    def test_guided_fingerprint_ignores_tutorial_changes(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            plugin = Path(temp)
            policy = plugin / "policy.md"
            policy.write_text("Policy")
            original = eval_runner.bundle_fingerprint(plugin)
            tutorial = plugin / "evals-tutorial" / "graders"
            tutorial.mkdir(parents=True)
            (tutorial / "tutorial.md").write_text("Tutorial rubric")
            self.assertEqual(original, eval_runner.bundle_fingerprint(plugin))
            policy.write_text("Revised policy")
            self.assertNotEqual(original, eval_runner.bundle_fingerprint(plugin))

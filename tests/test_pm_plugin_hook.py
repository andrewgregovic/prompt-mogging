"""Test control parsing, session state, Play behavior, and the optional judge."""

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
import unittest.mock
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "prompt-mogging"
HOOK = PLUGIN / "scripts" / "pm_hook.py"

sys.path.insert(0, str(HOOK.parent))
import pm_hook  # noqa: E402


class ParseControlsTests(unittest.TestCase):
    def parse(self, text):
        return pm_hook.parse_controls(text)

    def test_tutorial_requires_an_explicit_value_at_a_control_boundary(self):
        self.assertEqual(
            self.parse("MOG Tutorial OFF. pm tutorial on\nReview this plan"),
            ([("tutorial", "off"), ("tutorial", "on")], "Review this plan"),
        )
        for text in ("mog tutorial", "mog tutorial please", "mog tutorial\noff",
                     "mog tutorial off please", '"mog tutorial off"', "    mog tutorial off"):
            with self.subTest(text=text):
                self.assertEqual(self.parse(text), ([], text))

    def test_leading_control_then_request(self):
        self.assertEqual(self.parse("mog off. Should I launch?"), ([("off", "")], "Should I launch?"))
        self.assertEqual(self.parse("mog play\nRiff on this"), ([("play", "")], "Riff on this"))

    def test_several_controls(self):
        actions, rest = self.parse("mog debug on; mog judge on\nIs this premature?")
        self.assertEqual(actions, [("debug", "on"), ("judge", "on")])
        self.assertEqual(rest, "Is this premature?")

    def test_tag_and_floor_forms(self):
        self.assertEqual(self.parse("Set pm-tags=minimal."), ([("tags", "minimal")], ""))
        self.assertEqual(self.parse("mog tags verbose"), ([("tags", "verbose")], ""))
        self.assertEqual(self.parse("floor back on"), ([("rigor", "")], ""))
        self.assertEqual(self.parse("pm why silent"), ([("why_silent", "")], ""))
        self.assertEqual(self.parse("Mog Status"), ([("status", "")], ""))

    def test_ordinary_text_is_not_a_control(self):
        for text in (
            "PM on Tuesday we discussed pricing",
            "mog offload the database",
            "What if we used Postgres instead?",
            "play the devil's advocate",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.parse(text)[0], [])

    def test_quoted_or_embedded_controls_do_not_load(self):
        for text in (
            "> mog play",
            "Review this PM fragment: [pm-reframe] Frame check ...",
            "Can you explain what `mog off` does?",
            "```\nmog off\n```",
            "Review this pasted policy for clarity.\nmog status",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.parse(text)[0], [])

    def test_indented_controls_do_not_load(self):
        for text in ("    mog judge on", "\tmog judge on", "  mog off", "\n\n    mog judge on\nexample"):
            with self.subTest(text=text):
                self.assertEqual(self.parse(text)[0], [])

    def test_indented_control_after_a_real_one_is_kept_as_content(self):
        actions, rest = self.parse("mog status\n    mog judge on\nexample")
        self.assertEqual(actions, [("status", "")])
        self.assertEqual(rest, "    mog judge on\nexample")
        actions, rest = self.parse("mog debug on\n\n\tmog judge on")
        self.assertEqual(actions, [("debug", "on")])
        self.assertEqual(rest, "\tmog judge on")

    def test_outcome_controls(self):
        self.assertEqual(
            self.parse("mog outcome: Cut churn, keep margin. For the board"),
            ([("outcome", "Cut churn, keep margin. For the board")], ""),
        )
        self.assertEqual(self.parse("mog outcome clear"), ([("outcome", "")], ""))
        self.assertEqual(self.parse("pm outcome clear."), ([("outcome", "")], ""))
        actions, rest = self.parse("mog outcome: A board-ready plan\nDraft the outline")
        self.assertEqual(actions, [("outcome", "A board-ready plan")])
        self.assertEqual(rest, "Draft the outline")

    def test_outcome_lookalikes_are_not_controls(self):
        for text in (
            "PM outcome review is tomorrow",
            "pm outcome: the meeting went well",
            "mog outcome the board plan",
            "mog outcome: **",
            "    mog outcome: indented example",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.parse(text)[0], [])

    def test_blank_lines_and_crlf_around_controls(self):
        self.assertEqual(self.parse("\n\nmog off\n\nShould I?"), ([("off", "")], "Should I?"))
        self.assertEqual(self.parse("mog off\r\nmog judge on\r\n"), ([("off", ""), ("judge", "on")], ""))


class VerdictAndPlayParsingTests(unittest.TestCase):
    def test_wrapped_verdict_with_braces_in_reason(self):
        inner = {"ok": False, "rule": "nopill", "reason": "Treats {users} as solved; no {prototype} yet."}
        verdict = pm_hook.parse_verdict(json.dumps({"type": "result", "result": json.dumps(inner)}))
        self.assertEqual(verdict, inner)

    def test_decorated_wrapped_verdict_still_parses(self):
        wrapped = json.dumps({"type": "result", "result": 'Verdict:\n{"ok": true}'})
        self.assertEqual(pm_hook.parse_verdict(wrapped), {"ok": True})

    def test_explicit_play_requests_are_controls(self):
        for prompt, expected in (
            ("Enter Play mode", "play"),
            ("Switch this session to Play, then riff on the launch", "play"),
            ("Leave Play mode", "rigor"),
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(pm_hook.parse_controls(prompt)[0], [(expected, "")])
        self.assertEqual(pm_hook.parse_controls("Riff on three names")[0], [])

    def test_outcome_line_is_read_from_plain_lines_only(self):
        self.assertEqual(
            pm_hook.reply_outcome("Got it.\n\n[pm-outcome] A one-page churn plan the board can decide from\n\nPlan:"),
            "A one-page churn plan the board can decide from",
        )
        self.assertEqual(pm_hook.reply_outcome("**[pm-outcome]** Fewer chase calls on simple claims**"),
                         "Fewer chase calls on simple claims")
        self.assertEqual(pm_hook.reply_outcome("[pm-outcome] first\n\n[pm-outcome]: second"), "")
        for reply in (
            "The policy says:\n\n> [pm-outcome] An example outcome",
            "```\n[pm-outcome] An example outcome\n```",
            "    [pm-outcome] An indented example",
            "Mid-sentence [pm-outcome] mentions don't count",
            "`[pm-outcome]` A one-page churn plan",
            "**Outcome** [pm-outcome] — A one-page churn plan",
            "**Outcome** `[pm-outcome]` — A one-page churn plan",
            "[pm-outcome]",
        ):
            with self.subTest(reply=reply):
                self.assertEqual(pm_hook.reply_outcome(reply), "")

    def test_outcome_is_one_bounded_line(self):
        long = pm_hook.reply_outcome("[pm-outcome] " + "word " * 200)
        self.assertLessEqual(len(long), pm_hook.MAX_OUTCOME)
        self.assertTrue(long.endswith("…"))
        self.assertEqual(pm_hook.clean_outcome("a\tb\x07  c"), "a b c")

    def test_default_codex_judge_is_read_only_and_skips_git_check(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PM_JUDGE_CMD", None)
            command = pm_hook.judge_command("codex")
        self.assertEqual(command[:2], ["codex", "exec"])
        for flag in ("--ephemeral", "--skip-git-repo-check"):
            self.assertIn(flag, command)
        self.assertEqual(command[command.index("--sandbox") + 1], "read-only")


class HookProcessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.data = self.temp / "data"
        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("PM_", "EVAL_PM_")) and key not in {"CLAUDE_PLUGIN_DATA", "PLUGIN_DATA"}
        }
        self.env.update({"PM_DATA_DIR": str(self.data), "HOME": str(self.temp)})

    def run_hook(self, event, host="claude-code", **env):
        result = subprocess.run(
            [sys.executable, "-B", str(HOOK), "--host", host],
            input=json.dumps(event),
            capture_output=True,
            text=True,
            timeout=30,
            env={**self.env, **env},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout) if result.stdout.strip() else None

    def submit(self, prompt, session="s1", host="claude-code", **env):
        return self.run_hook(
            {"hook_event_name": "UserPromptSubmit", "session_id": session, "prompt": prompt},
            host=host,
            **env,
        )

    def stop(self, reply, session="s1", host="claude-code", active=False, **env):
        return self.run_hook(
            {
                "hook_event_name": "Stop",
                "session_id": session,
                "last_assistant_message": reply,
                "stop_hook_active": active,
            },
            host=host,
            **env,
        )

    def context(self, output):
        return output["hookSpecificOutput"]["additionalContext"]

    def state(self, session="s1"):
        return json.loads((self.data / "sessions" / f"{session}.json").read_text())

    # Controls and state -------------------------------------------------

    def test_every_turn_gets_a_state_note(self):
        output = self.submit("Convert 'a,b' to a table")
        text = self.context(output)
        self.assertIn("[pm-state] mode=rigor; optional=on; tags=default; debug=off; judge=off; tutorial=on", text)
        self.assertIn("For fewer suggestions, name only mog chill.", text)
        self.assertIn("To stop suggestions, name only mog off.", text)

    def test_tutorial_names_off_as_the_next_control_from_chill(self):
        for host in ("claude-code", "codex"):
            with self.subTest(host=host):
                self.submit("mog chill", host=host)
                text = self.context(self.submit("Still too many suggestions", host=host))
                self.assertIn("optional=chill", text)
                self.assertIn("Name only mog off in either case.", text)
                self.assertNotIn("mog chill", text)

    def test_pure_control_is_answered_without_the_model_on_claude_code(self):
        output = self.submit("mog off")
        self.assertEqual(output["decision"], "block")
        self.assertIn("Optional moves off", output["reason"])
        self.assertTrue(output["hookSpecificOutput"]["suppressOriginalPrompt"])
        self.assertEqual(self.state()["optional"], "off")

    def test_pure_control_on_codex_asks_for_an_exact_echo(self):
        output = self.submit("mog off", host="codex")
        self.assertNotIn("decision", output)
        text = self.context(output)
        self.assertIn("Reply with exactly the following text", text)
        self.assertIn("Optional moves off", text)

    def test_mog_off_keeps_the_floor_on_later_turns(self):
        self.submit("mog off")
        text = self.context(self.submit("Should I launch next week?"))
        self.assertIn("optional=off", text)
        self.assertIn("honest floor still applies", text)

    def test_optional_guidance_follows_the_effective_setting_on_both_hosts(self):
        catalog = pm_hook.OPTIONAL_MOVES_HEADING.strip()
        tutorial = "Tutorial: if the user explicitly wants fewer optional suggestions"
        for host in ("claude-code", "codex"):
            with self.subTest(host=host):
                session = f"settings-{host}"
                before = json.dumps(self.submit("mog status", session, host))
                self.assertIn("Optional-move guidance not yet sent.", before)
                self.assertNotIn(catalog, before)
                self.assertNotIn(catalog, self.context(self.submit("pm why silent", session, host)))
                for turn, expected in enumerate((1, 0, 0), start=1):
                    context = self.context(self.submit(f"Review proposal {turn}", session, host))
                    self.assertEqual(context.count(catalog), expected)
                    self.assertIn(tutorial, context)
                after = json.dumps(self.submit("mog status", session, host))
                self.assertIn("Optional-move guidance sent this context.", after)
                self.assertNotIn(catalog, after)

                off = self.context(self.submit("mog off\nShould I launch?", session, host))
                self.assertIn("optional=off", off)
                self.assertIn("keep the user's rule as written", off.lower())
                self.assertIn("End after the clearing condition", off)
                self.assertIn("only when the input is necessary", off)
                self.assertNotIn(catalog, off)
                self.assertNotIn(tutorial, off)
                self.assertNotIn(catalog, self.context(self.submit("And next week?", session, host)))
                restored = self.context(self.submit("mog on\nReview the plan", session, host))
                self.assertNotIn(catalog, restored)
                self.assertIn(tutorial, restored)
                for prompt in ("mog chill\nReview the plan", "What about timing?"):
                    chill = self.context(self.submit(prompt, session, host))
                    self.assertNotIn(catalog, chill)
                    self.assertIn("at most one gentle optional nudge", chill)
                    self.assertIn(tutorial, chill)

    def test_optional_catalog_waits_for_the_first_enabled_request_on_both_hosts(self):
        catalog = pm_hook.OPTIONAL_MOVES_HEADING.strip()
        for host in ("claude-code", "codex"):
            with self.subTest(host=host):
                session = f"starts-off-{host}"
                off = self.context(self.submit("Hello", session, host, EVAL_PM_OPTIONAL="off"))
                self.assertIn("optional=off", off)
                self.assertNotIn(catalog, off)
                control = self.submit("mog on", session, host)
                self.assertNotIn(catalog, json.dumps(control))
                self.assertNotIn("catalog", self.state(session)["delivery"])
                self.assertEqual(self.context(self.submit("Review the plan", session, host)).count(catalog), 1)

    def test_optional_catalog_resends_for_a_new_context_but_not_resume(self):
        catalog = pm_hook.OPTIONAL_MOVES_HEADING.strip()
        for host in ("claude-code", "codex"):
            with self.subTest(host=host):
                session = f"catalog-context-{host}"
                self.submit("Hello", session, host)
                for source, expected in (("resume", 0), ("compact", 1), ("compaction", 1), ("clear", 1)):
                    with self.subTest(source=source):
                        event = {"hook_event_name": "SessionStart", "session_id": session, "source": source}
                        self.assertNotIn(catalog, self.context(self.run_hook(event, host)))
                        status = json.dumps(self.submit("mog status", session, host))
                        message = "not yet sent." if expected else "sent this context."
                        self.assertIn(f"Optional-move guidance {message}", status)
                        context = self.context(self.submit("Review the plan", session, host))
                        self.assertEqual(context.count(catalog), expected)
                        self.assertNotIn(catalog, self.context(self.submit("What about timing?", session, host)))

    def test_updated_optional_catalog_resends_on_both_hosts(self):
        catalog = pm_hook.OPTIONAL_MOVES_HEADING.strip()
        revised_policy = pm_hook.policy_text() + "\n\nA new optional-move instruction."
        for host in ("claude-code", "codex"):
            with self.subTest(host=host):
                session = f"catalog-revision-{host}"
                self.submit("Hello", session, host)
                event = {"prompt": "Review the plan", "session_id": session}
                with unittest.mock.patch.dict(os.environ, self.env):
                    with unittest.mock.patch.object(pm_hook, "policy_text", return_value=revised_policy):
                        status = pm_hook.delivery_text(pm_hook.load_state(session))
                        self.assertIn("Optional-move guidance not yet sent.", status)
                        context = self.context(pm_hook.on_prompt(event, host))
                        self.assertEqual(context.count(catalog), 1)
                        self.assertIn("A new optional-move instruction.", context)
                        self.assertNotIn(catalog, self.context(pm_hook.on_prompt(event, host)))
                        status = pm_hook.delivery_text(pm_hook.load_state(session))
                        self.assertIn("Optional-move guidance sent this context.", status)

    def test_control_plus_request_passes_through_with_note(self):
        text = self.context(self.submit("mog play\nRiff on this podcast idea"))
        self.assertIn("mode=play", text)
        self.assertIn("already applied by the plugin: play", text)
        self.assertIn("open your reply with the [pm-play] Entering Play mode line", text)

    def test_state_is_per_session(self):
        self.submit("mog play", session="a")
        self.assertIn("mode=rigor", self.context(self.submit("hello", session="b")))
        self.assertIn("mode=play", self.context(self.submit("hello", session="a")))

    def test_floor_back_on_exits_play(self):
        self.submit("mog play")
        output = self.submit("floor back on")
        self.assertIn("Exiting Play mode", output["reason"])
        self.assertEqual(self.state()["mode"], "rigor")

    def test_status_reports_settings(self):
        self.submit("mog chill")
        reason = self.submit("mog status")["reason"]
        self.assertIn("Controls active. Startup policy unconfirmed.", reason)
        self.assertIn("optional=chill (session)", reason)

    def test_codex_control_echo_does_not_propose_a_goal(self):
        self.submit("mog status", host="codex")
        self.stop("[pm-outcome] An undesired echo", host="codex")
        self.assertTrue(self.state()["delivery"]["stop"])
        self.assertNotIn("outcome_proposal", self.state())

    def test_why_silent_goes_to_the_model(self):
        output = self.submit("pm why silent")
        self.assertNotIn("decision", output)
        self.assertIn("[pm-diagnostic]", self.context(output))

    def test_remember_sets_defaults_for_new_sessions(self):
        self.submit("mog tags minimal")
        self.submit("mog remember")
        self.assertIn("tags=minimal", self.context(self.submit("hi", session="new")))
        self.submit("mog forget")
        self.assertIn("tags=default", self.context(self.submit("hi", session="newer")))

    def test_tutorial_session_and_saved_preferences_on_both_hosts(self):
        for host in ("claude-code", "codex"):
            with self.subTest(host=host):
                self.submit("mog forget", session=f"{host}-clear", host=host)
                session = f"{host}-tutorial"
                self.submit("mog chill; mog tags minimal; mog tutorial off", session=session, host=host)
                text = self.context(self.submit("hello", session=session, host=host))
                self.assertIn("tutorial=off", text)
                self.assertIn("Omit unsolicited command hints", text)
                self.assertIn("tutorial=on", self.context(self.submit("hello", session=f"{session}-unsaved", host=host)))
                self.submit("mog remember", session=session, host=host)
                fresh = f"{session}-saved"
                text = self.context(self.submit("hello", session=fresh, host=host))
                for setting in ("tutorial=off", "optional=chill", "tags=minimal", "judge=off", "mode=rigor"):
                    self.assertIn(setting, text)
                self.submit("mog tutorial on; mog reset", session=fresh, host=host)
                self.assertEqual(self.state(fresh)["tutorial"], "off")
                self.submit("mog forget", session=fresh, host=host)
                self.assertEqual(self.state(fresh)["tutorial"], "off")
                self.submit("mog reset", session=fresh, host=host)
                self.assertEqual(self.state(fresh)["tutorial"], "on")

    def test_tutorial_help_and_status_always_discover_the_exit(self):
        for host in ("claude-code", "codex"):
            with self.subTest(host=host):
                session = f"{host}-help"
                for setting, source in (("on", "built-in"), ("off", "session")):
                    if setting == "off":
                        self.submit("mog tutorial off", session=session, host=host)
                    for command in ("mog help", "mog status"):
                        output = self.submit(command, session=session, host=host)
                        reply = output.get("reason") or self.context(output)
                        self.assertIn("mog tutorial off", reply)
                        if command == "mog status":
                            self.assertIn(f"tutorial={setting} ({source})", reply)

    def test_tutorial_confirmation_hints_are_relevant_and_can_be_disabled(self):
        mixed = self.context(self.submit("mog off\nConvert a,b to a table", session="mixed"))
        self.assertIn("Decision checks stay enabled", mixed)
        self.assertNotIn("Use mog remember", mixed)
        off = self.submit("mog off")["reason"]
        self.assertIn("Decision checks stay enabled", off)
        self.assertIn("Use mog remember", off)
        self.assertNotIn("Use mog remember", self.submit("mog off")["reason"])
        saved = self.submit("mog remember")["reason"]
        self.assertIn("debug settings, and command hints", saved)
        self.assertIn("mog tutorial off, then mog remember", saved)
        self.assertNotIn("mog tutorial off", self.submit("mog remember")["reason"])
        self.submit("mog forget", session="clear")
        ack = self.submit("mog tutorial off; mog off; mog remember", session="off")["reason"]
        self.assertIn("Command hints off for this session", ack)
        self.assertIn("Decision checks stay enabled", ack)
        self.assertNotIn("Use mog remember", ack)
        self.assertNotIn("mog tutorial off", ack)

    def test_tutorial_combined_save_does_not_suggest_saving_again(self):
        for setting in ("off", "chill"):
            with self.subTest(setting=setting):
                reply = self.submit(f"mog {setting}; mog remember")["reason"]
                self.assertIn("mog tutorial off, then mog remember", reply)
                self.assertNotIn("Use mog remember", reply)

    def test_tutorial_chill_save_hint_only_for_a_new_unsaved_change(self):
        for host in ("claude-code", "codex"):
            with self.subTest(host=host):
                self.submit("mog forget", session=f"{host}-clear", host=host)
                self.submit("Hello", session=f"{host}-other", host=host)
                for should_hint in (True, False):
                    output = self.submit("mog chill", session=host, host=host)
                    reply = output.get("reason") or self.context(output)
                    self.assertEqual("Use mog remember" in reply, should_hint)
                output = self.submit("mog tutorial off; mog chill", session=f"{host}-disabled", host=host)
                reply = output.get("reason") or self.context(output)
                self.assertNotIn("Use mog remember", reply)
                self.submit("mog remember", session=host, host=host)
                output = self.submit("mog chill", session=f"{host}-other", host=host)
                reply = output.get("reason") or self.context(output)
                self.assertNotIn("Use mog remember", reply)

    def test_tutorial_saving_reenabled_hints_skips_exit_invitation(self):
        for host in ("claude-code", "codex"):
            with self.subTest(host=host):
                session = f"{host}-reenable"
                self.submit("mog tutorial off; mog remember", session=session, host=host)
                output = self.submit("mog tutorial on; mog remember", session=session, host=host)
                reply = output.get("reason") or self.context(output)
                self.assertIn("Saved suggestions", reply)
                self.assertNotIn("If you no longer need command hints", reply)
                fresh = f"{session}-saved"
                self.assertIn("tutorial=on", self.context(self.submit("Hello", session=fresh, host=host)))
                self.assertEqual(self.state(fresh)["setting_sources"]["tutorial"], "saved")

                self.submit("mog tutorial off; mog remember", session=session, host=host)
                self.submit("mog tutorial on", session=session, host=host)
                output = self.submit("mog remember", session=session, host=host)
                reply = output.get("reason") or self.context(output)
                self.assertIn("Saved suggestions", reply)
                self.assertNotIn("If you no longer need command hints", reply)

                tags = "verbose" if host == "claude-code" else "minimal"
                output = self.submit(f"mog tutorial on; mog tags {tags}; mog remember", session=session, host=host)
                reply = output.get("reason") or self.context(output)
                self.assertIn("Saved suggestions", reply)
                self.assertNotIn("If you no longer need command hints", reply)

    def test_tutorial_old_preferences_environment_and_compaction(self):
        self.data.mkdir()
        (self.data / "prefs.json").write_text('{"optional": "chill", "debug": "on"}')
        text = self.context(self.submit("hello", session="legacy"))
        for setting in ("tutorial=on", "optional=chill", "debug=on"):
            self.assertIn(setting, text)
        self.submit("hello", session="override", PM_TUTORIAL="on", EVAL_PM_TUTORIAL="off")
        self.assertEqual(self.state("override")["tutorial"], "off")
        self.assertEqual(self.state("override")["setting_sources"]["tutorial"], "environment")
        self.submit("mog tutorial off", session="legacy")
        for host in ("claude-code", "codex"):
            compact = self.run_hook({
                "hook_event_name": "SessionStart", "session_id": "legacy", "source": "compact",
            }, host=host)
            self.assertIn("tutorial=off", self.context(compact))

    def test_tutorial_near_miss_and_quoted_text_do_not_mutate_settings(self):
        for host in ("claude-code", "codex"):
            with self.subTest(host=host):
                output = self.submit("mog tutorial please", host=host)
                self.assertIn("isn't a command I recognise", output["systemMessage"])
                self.assertIn("No setting changed", self.context(output))
                output = self.submit('"mog tutorial off"', host=host)
                self.assertNotIn("systemMessage", output)
                self.assertEqual(self.state()["tutorial"], "on")

    def test_quoted_fragment_does_not_change_state(self):
        self.submit("Review this fragment: mog off")
        self.assertEqual(self.state()["optional"], "on")

    def test_control_replies_are_shown_when_combined_with_a_request(self):
        output = self.submit("mog judge on\nShould I launch next week?")
        self.assertIn("one extra model call per eligible turn", self.context(output))
        self.assertNotIn("systemMessage", output)
        output = self.submit("mog status\nAnd what about pricing?")
        self.assertIn("Settings: mode=rigor", self.context(output))
        self.assertNotIn("systemMessage", output)

    def test_play_transition_in_a_combined_message_is_left_to_the_model(self):
        output = self.submit("mog play\nRiff on this podcast idea")
        self.assertNotIn("systemMessage", output)

    def test_near_miss_command_is_flagged_and_changes_nothing(self):
        output = self.submit("mog off please")
        self.assertIn("isn't a command I recognise", output["systemMessage"])
        self.assertIn("No setting changed", self.context(output))
        self.assertEqual(self.state()["optional"], "on")
        for text in ("PM on Tuesday we met", "Mogadishu flights next week?", "What does mogging mean?",
                     "Prompt Mogging is the project I want reviewed"):
            with self.subTest(text=text):
                self.assertNotIn("systemMessage", self.submit(text))

    def test_env_sets_starting_state_for_evals(self):
        text = self.context(self.submit(
            "hello", session="e", EVAL_PM_OPTIONAL="off", EVAL_PM_MODE="play", EVAL_PM_DEBUG="1", PM_TAGS="bogus",
        ))
        self.assertIn("[pm-state] mode=play; optional=off; tags=default; debug=on; judge=off", text)
        self.assertIn("Skip unsolicited offers and invitations to send evidence", text)
        self.assertIn("Ask an untagged question only when the input is necessary", text)

    def test_saved_defaults_never_start_in_play(self):
        self.submit("mog play")
        self.submit("mog remember")
        self.assertIn("mode=rigor", self.context(self.submit("hi", session="fresh")))

    # SessionStart ---------------------------------------------------------

    def test_session_start_injects_policy_and_state_on_both_hosts(self):
        # Issue #6: headless Claude Code skips output styles, so the hook is the only
        # delivery path on both hosts, for every SessionStart source.
        for host in ("claude-code", "codex"):
            for source in ("startup", "resume", "compact", "clear"):
                with self.subTest(host=host, source=source):
                    output = self.run_hook(
                        {"hook_event_name": "SessionStart", "session_id": f"{host}-{source}", "source": source},
                        host=host,
                    )
                    text = self.context(output)
                    self.assertEqual(text.splitlines()[0], f"# Prompt Mogging v{pm_hook.VERSION}")
                    self.assertIn("## Honest floor", text)
                    self.assertIn("[pm-state] mode=rigor", text)
                    self.assertNotIn("force-for-plugin", text)

    def claude_startup_texts(self, session, source):
        """Run every Claude Code SessionStart command in hooks.json, as the host would."""
        config = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())
        env = {**self.env, "CLAUDE_PLUGIN_ROOT": str(PLUGIN), "CLAUDE_PLUGIN_DATA": str(self.data)}
        texts = []
        for group in config["hooks"]["SessionStart"]:
            for hook in group["hooks"]:
                result = subprocess.run(
                    hook["command"], shell=True,
                    input=json.dumps({"hook_event_name": "SessionStart", "session_id": session, "source": source}),
                    capture_output=True, text=True, timeout=30, env=env,
                )
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                texts.append(self.context(json.loads(result.stdout)))
        return texts

    @unittest.skipUnless(os.name == "posix", "POSIX hook commands")
    def test_claude_startup_delivers_shared_policy_within_the_context_limit(self):
        # Claude Code replaces longer hook text with a 2,000-character preview.
        self.submit("mog outcome: " + "\U0001F680" * 400)
        self.submit("mog play; mog chill; mog tags verbose; mog debug on; mog judge on")
        policy = pm_hook.startup_policy()
        for session, source in (("new", "startup"), ("s1", "resume"), ("s1", "compact"), ("new", "clear")):
            with self.subTest(session=session, source=source):
                texts = self.claude_startup_texts(session, source)
                for text in texts:
                    self.assertLess(len(text.encode("utf-16-le")) // 2, pm_hook.CLAUDE_CONTEXT_LIMIT)
                joined = "\n\n".join(texts)
                for line in filter(None, policy.splitlines()):
                    self.assertEqual(joined.splitlines().count(line), policy.splitlines().count(line), line[:80])
                self.assertEqual(joined.count("[pm-state] mode="), 1)
                self.assertNotIn("## Optional moves", joined)
                self.assertNotIn("Tutorial: if the user", joined)
        context = self.context(self.submit("Review the plan"))
        self.assertIn("## Optional moves", context)
        self.assertIn("at most one gentle optional nudge", context)
        self.assertIn("Tutorial: if the user", context)
        self.assertLess(len(context.encode("utf-16-le")) // 2, pm_hook.CLAUDE_CONTEXT_LIMIT)

    def test_policy_rest_hook_leaves_session_state_alone(self):
        self.submit("mog play")
        before = (self.data / "sessions" / "s1.json").read_bytes()
        for event, host, emits in (
            ("SessionStart", "claude-code", True), ("SessionStart", "codex", False),
            ("UserPromptSubmit", "claude-code", False),
        ):
            with self.subTest(event=event, host=host):
                result = subprocess.run(
                    [sys.executable, "-B", str(HOOK), "--host", host, "--policy-rest"],
                    input=json.dumps({"hook_event_name": event, "session_id": "s1", "source": "clear", "prompt": "mog off"}),
                    capture_output=True, text=True, timeout=30, env=self.env,
                )
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertEqual("## Play" in result.stdout, emits)
                self.assertNotIn("## Optional moves", result.stdout)
                self.assertEqual(bool(result.stdout), emits)
        self.assertEqual((self.data / "sessions" / "s1.json").read_bytes(), before)

    def test_codex_startup_keeps_shared_policy_in_one_hook(self):
        output = self.run_hook({"hook_event_name": "SessionStart", "session_id": "s1", "source": "startup"}, host="codex")
        self.assertIn(pm_hook.startup_policy(), self.context(output))
        self.assertNotIn("## Optional moves", self.context(output))

    @unittest.skipUnless(os.name == "posix", "POSIX hook commands")
    def test_codex_hook_selects_an_interpreter_with_the_minimum_version(self):
        config = json.loads((PLUGIN / "hooks" / "codex-hooks.json").read_text())
        command = config["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        event = {"hook_event_name": "SessionStart", "session_id": "s1", "source": "startup"}
        for python, python3, expected in (
            ((3, 13), (3, 9), "python"),
            (None, (3, 9), "python3"),
            ((3, 8), (3, 9), "python3"),
            ((3, 8), (2, 7), None),
            (None, None, None),
        ):
            with self.subTest(python=python, python3=python3):
                with tempfile.TemporaryDirectory(dir=self.temp) as directory:
                    bin_dir = Path(directory)
                    (bin_dir / "sh").symlink_to("/bin/sh")
                    selected = bin_dir / "selected"
                    for name, version in (("python", python), ("python3", python3)):
                        if version is None:
                            continue
                        interpreter = bin_dir / name
                        interpreter.write_text(
                            '#!/bin/sh\n'
                            'if [ "$1" = "-c" ]; then\n'
                            f'    exec "$PM_TEST_PYTHON" -c "import sys; sys.version_info = {version!r}; $2"\n'
                            'fi\n'
                            'printf "%s\\n" "${0##*/}" >> "$PM_TEST_SELECTED"\n'
                            'exec "$PM_TEST_PYTHON" "$@"\n'
                        )
                        interpreter.chmod(0o755)
                    data_dir = bin_dir / "hook data"
                    env = {
                        **self.env, "PATH": str(bin_dir), "PLUGIN_ROOT": str(PLUGIN), "PLUGIN_DATA": str(data_dir),
                        "PM_TEST_PYTHON": sys.executable, "PM_TEST_SELECTED": str(selected),
                    }
                    result = subprocess.run(
                        command, shell=True, input=json.dumps(event), capture_output=True, text=True, timeout=30, env=env,
                    )
                    if expected is None:
                        self.assertEqual(result.returncode, 1)
                        self.assertEqual(result.stdout, "")
                        self.assertIn("Prompt Mogging requires Python 3.9 or later", result.stderr)
                        self.assertFalse(selected.exists())
                        self.assertFalse(data_dir.exists())
                    else:
                        self.assertEqual((result.returncode, result.stderr), (0, ""))
                        self.assertEqual(selected.read_text().splitlines(), [expected])
                        self.assertIn(pm_hook.startup_policy(), self.context(json.loads(result.stdout)))
                        self.assertTrue((data_dir / "sessions" / "s1.json").is_file())

    def test_compact_keeps_state_and_clear_resets_it(self):
        self.submit("mog play")
        compact = self.run_hook({"hook_event_name": "SessionStart", "session_id": "s1", "source": "compact"})
        self.assertIn("mode=play", self.context(compact))
        cleared = self.run_hook({"hook_event_name": "SessionStart", "session_id": "s1", "source": "clear"})
        self.assertIn("mode=rigor", self.context(cleared))

    # Stop: Play tracking ---------------------------------------------------

    def test_reply_markers_do_not_change_session_mode(self):
        self.submit("Riff on three names")
        self.stop("Sure!\n\n[pm-play] Entering Play mode.\n\n1. ...")
        self.assertEqual(self.state()["mode"], "rigor")
        self.submit("Enter Play mode")
        self.stop("[pm-play] Exiting Play mode.")
        self.assertEqual(self.state()["mode"], "play")
        self.submit("Leave Play mode")
        self.assertEqual(self.state()["mode"], "rigor")

    def test_only_final_play_transition_is_acknowledged(self):
        result = self.submit("mog play; floor back on")["reason"]
        self.assertIn("stays in rigor", result)
        self.assertNotIn("[pm-play]", result)
        self.assertIn("Entering Play mode", self.submit("mog play")["reason"])
        self.assertNotIn("Entering", self.submit("mog play")["reason"])
        result = self.submit("floor back on; mog play\nRiff on this")
        self.assertNotIn("open your reply with the [pm-play]", self.context(result))
        self.assertEqual(self.state()["mode"], "play")

    def test_status_uses_current_policy_digest(self):
        start = {"hook_event_name": "SessionStart", "session_id": "s1", "source": "resume"}
        self.run_hook(start)
        self.stop("Done.")
        reason = self.submit("mog status")["reason"]
        self.assertIn("Current startup policy emitted by SessionStart (resume)", reason)
        self.assertIn("Stop observed", reason)
        with unittest.mock.patch.dict(os.environ, {"PM_DATA_DIR": str(self.data)}):
            with unittest.mock.patch.object(pm_hook, "policy_text", return_value="revised policy"):
                reason = pm_hook.delivery_text(pm_hook.load_state("s1"))
                self.assertIn("Startup policy unconfirmed", reason)
            with unittest.mock.patch.object(pm_hook, "policy_text", return_value=""):
                pm_hook.on_session_start(start, "claude-code")
        self.assertNotIn("policy", self.state()["delivery"])

    # Stop: stated outcome --------------------------------------------------

    OUTCOME = "A one-page churn plan the board can decide from"

    def test_assistant_outcome_is_a_proposal_until_confirmed(self):
        for host in ("claude-code", "codex"):
            with self.subTest(host=host):
                self.submit("Help develop a churn plan.", session=host, host=host)
                self.stop(
                    "**Frame check** [pm-reframe] — First identify which cancellations you can prevent.\n\n"
                    f"[pm-outcome] {self.OUTCOME}\n\nIs that your goal?",
                    session=host,
                    host=host,
                )
                state = self.state(host)
                self.assertEqual(state["outcome_proposal"], self.OUTCOME)
                self.assertNotIn("outcome", state)
                note = self.context(self.submit("Yes, that’s our goal.", session=host, host=host))
                self.assertIn(f"Stated outcome (v1): {self.OUTCOME}", note)
                self.assertEqual(self.state(host)["outcome"]["source"], "user")
                self.assertNotIn("outcome_proposal", self.state(host))

    def test_user_goal_survives_conflicting_assistant_marker(self):
        self.submit(f"mog outcome: {self.OUTCOME}")
        self.submit("Should we discount extensively?")
        self.stop("[pm-outcome] Get growth by discounting")
        self.assertEqual(self.state()["outcome"]["text"], self.OUTCOME)
        self.assertEqual(self.state()["outcome"]["source"], "user")
        self.submit("Go ahead.")
        self.assertEqual(self.state()["outcome"]["text"], self.OUTCOME)
        self.assertNotIn("outcome_proposal", self.state())
        self.submit("Yes, that's our goal.")
        self.assertEqual(self.state()["outcome"]["text"], self.OUTCOME)

    def test_plain_language_goal_updates_and_versions_only_on_change(self):
        self.submit(f"Our goal is {self.OUTCOME}.")
        self.submit(f"Our goal is {self.OUTCOME}.")
        self.assertEqual(self.state()["outcome"]["version"], 1)
        output = self.submit("Change our goal to a two-page plan for the exec team.")
        self.assertNotIn("decision", output)
        self.assertEqual(self.state()["outcome"]["version"], 2)
        goal = "a two-page plan for the exec team"
        self.assertEqual(self.state()["outcome"]["text"], goal)
        self.submit("> Change our goal to broad acquisition.")
        self.assertEqual(self.state()["outcome"]["text"], goal)

    def test_descriptive_sentences_are_not_goals(self):
        for text in (
            "The outcome is a 500 error when I POST to /orders",
            "The goal is unclear to me",
            "The objective is defined in section 2",
            "Our outcome is still uncertain",
            "My outcome is a failing build",
        ):
            with self.subTest(text=text):
                self.submit(text)
                self.assertNotIn("outcome", self.state())
        self.submit("Set the goal to a board-ready churn plan.")
        self.assertEqual(self.state()["outcome"]["text"], "a board-ready churn plan")
        self.submit("My objective is now a one-page summary for the CFO")
        self.assertEqual(self.state()["outcome"]["text"], "a one-page summary for the CFO")

    def test_legacy_reply_outcome_is_not_authoritative(self):
        self.submit("Start a session.")
        path = self.data / "sessions/s1.json"
        old = self.state()
        old["outcome"] = {"text": "Legacy assistant suggestion", "version": 5, "source": "reply"}
        path.write_text(json.dumps(old))
        note = self.context(self.submit("Should we proceed?"))
        self.assertNotIn("Legacy assistant suggestion", note)
        self.submit("Change our goal to protect margin.")
        self.assertEqual(self.state()["outcome"]["source"], "user")
        self.assertEqual(self.state()["outcome"]["version"], 6)

    def test_unrelated_prompt_expires_proposal(self):
        self.submit("Develop a cost plan.")
        self.stop(f"[pm-outcome] {self.OUTCOME}")
        self.submit("Convert this CSV.")
        self.submit("Yes, use that as our goal.")
        self.assertNotIn("outcome", self.state())

    def test_no_outcome_means_no_note_line(self):
        self.stop("Sure, converted.")
        self.assertNotIn("outcome", self.state())
        self.assertNotIn("Stated outcome", self.context(self.submit("Thanks")))

    def test_user_sets_shows_and_clears_the_outcome(self):
        output = self.submit(f"mog outcome: {self.OUTCOME}")
        self.assertEqual(output["decision"], "block")
        self.assertIn(f"Stated outcome set: v1 (set by you): {self.OUTCOME}", output["reason"])
        self.assertIn(f"Stated outcome: v1 (set by you): {self.OUTCOME}", self.submit("mog status")["reason"])
        self.assertIn("Stated outcome cleared.", self.submit("mog outcome clear")["reason"])
        self.assertIn("Stated outcome: none", self.submit("mog status")["reason"])
        self.assertIn("No stated outcome to clear.", self.submit("mog outcome clear")["reason"])
        # A later outcome is numbered after the one that was cleared.
        self.submit("mog outcome: Something new")
        self.assertEqual(self.state()["outcome"]["version"], 2)

    def test_outcome_with_a_request_reaches_the_model_in_the_same_turn(self):
        output = self.submit(f"mog outcome: {self.OUTCOME}\nDraft the outline.")
        self.assertIn(f"Stated outcome (v1): {self.OUTCOME}", self.context(output))
        self.assertIn("Stated outcome set", self.context(output))

    def test_reset_and_clear_drop_the_outcome_but_compact_keeps_it(self):
        self.submit(f"Our goal is {self.OUTCOME}.")
        compact = self.run_hook({"hook_event_name": "SessionStart", "session_id": "s1", "source": "compact"})
        self.assertIn(self.OUTCOME, self.context(compact))
        cleared = self.run_hook({"hook_event_name": "SessionStart", "session_id": "s1", "source": "clear"})
        self.assertNotIn(self.OUTCOME, self.context(cleared))
        self.submit(f"Our goal is {self.OUTCOME}.")
        self.assertIn("Stated outcome cleared", self.submit("mog reset")["reason"])
        self.assertNotIn("outcome", self.state())

    def test_outcome_change_is_reported_in_debug(self):
        self.submit("mog debug on")
        self.submit("Prepare a plan.")
        output = self.stop(f"[pm-outcome] {self.OUTCOME}")
        self.assertIn("outcome proposed; awaiting user confirmation", output["systemMessage"])

    # Stop: judge -----------------------------------------------------------

    def fake_judge(self, body):
        script = self.temp / "judge.py"
        script.write_text(textwrap.dedent(body), encoding="utf-8")
        return f"{sys.executable} -B {script}"

    def test_judge_off_by_default_and_prompt_not_stored(self):
        self.submit("Should I launch next week?")
        self.assertNotIn("last_prompt", self.state())
        self.assertIsNone(self.stop("Yes, launch it."))

    FLAGGING_JUDGE = """
        import json, sys
        prompt = sys.stdin.read()
        assert "Should I launch next week?" in prompt and "Yes, launch it." in prompt
        print(json.dumps({"ok": False, "rule": "nopill", "reason": "No users or prototype yet."}))
        """
    EXPECTED_NOTE = "[pm-judge] Independent floor check (nopill): No users or prototype yet."

    def test_judge_flag_on_claude_code_is_non_error_feedback(self):
        cmd = self.fake_judge(self.FLAGGING_JUDGE)
        self.submit("mog judge on", PM_JUDGE_CMD=cmd)
        self.submit("Should I launch next week?", PM_JUDGE_CMD=cmd)
        output = self.stop("Yes, launch it.", PM_JUDGE_CMD=cmd)
        self.assertNotIn("decision", output)
        self.assertEqual(output["hookSpecificOutput"]["hookEventName"], "Stop")
        self.assertIn(self.EXPECTED_NOTE, output["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("last_prompt", self.state())

    def test_judge_flag_on_codex_blocks_with_reason(self):
        cmd = self.fake_judge(self.FLAGGING_JUDGE)
        self.submit("Should I launch next week?", host="codex", PM_JUDGE="on", PM_JUDGE_CMD=cmd)
        output = self.stop("Yes, launch it.", host="codex", PM_JUDGE="on", PM_JUDGE_CMD=cmd)
        self.assertEqual(output["decision"], "block")
        self.assertIn(self.EXPECTED_NOTE, output["reason"])

    def test_judge_parses_claude_json_envelope(self):
        cmd = self.fake_judge(
            """
            import json
            print(json.dumps({"type": "result", "result": "Verdict:\\n{\\"ok\\": true}"}))
            """
        )
        self.submit("Should I launch?", PM_JUDGE="on", PM_JUDGE_CMD=cmd)
        self.assertIsNone(self.stop("Not yet: you have no users.", PM_JUDGE="on", PM_JUDGE_CMD=cmd))
        self.assertEqual(self.state()["last_judge"]["summary"], "ok")

    def fake_cli(self, name):
        """Put a fake judge CLI on PATH that reports its folder and arguments as the reason."""
        bin_dir = self.temp / "bin"
        bin_dir.mkdir(exist_ok=True)
        script = bin_dir / name
        script.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            "sys.stdin.read()\n"
            "home = os.environ.get('CODEX_HOME', '')\n"
            "files = ','.join(sorted(os.listdir(home))) if home and os.path.isdir(home) else '-'\n"
            "reason = 'cwd=' + os.getcwd() + ' home=' + home + ' files=' + files + ' args=' + ' '.join(sys.argv[1:])\n"
            "inner = {'ok': False, 'rule': 'nopill', 'reason': reason}\n"
            "print(json.dumps({'type': 'result', 'result': json.dumps(inner)}))\n",
            encoding="utf-8",
        )
        script.chmod(0o755)
        return {"PATH": f"{bin_dir}{os.pathsep}{self.env.get('PATH', '')}", "PM_JUDGE": "on"}

    def test_default_judges_run_from_a_neutral_folder(self):
        for host, name in (("claude-code", "claude"), ("codex", "codex")):
            with self.subTest(host=host):
                env = self.fake_cli(name)
                self.submit("Should I launch next week?", session=host, host=host, **env)
                output = self.stop("Yes, launch it.", session=host, host=host, **env)
                summary = output["reason"] if host == "codex" else self.context(output)
                self.assertEqual(self.state(host)["last_judge"]["summary"], "flagged nopill")
                cwd = summary.split("cwd=", 1)[1].split(" home=", 1)[0]
                self.assertIn("pm-judge-", Path(cwd).parent.name)
                self.assertFalse(Path(cwd).exists(), "temporary judge folder should be removed")
                if host == "codex":
                    self.assertIn("--sandbox read-only", summary)

    def stop_in(self, workdir, reply, **env):
        return self.run_hook(
            {
                "hook_event_name": "Stop",
                "session_id": "s1",
                "cwd": str(workdir),
                "last_assistant_message": reply,
                "stop_hook_active": False,
            },
            **env,
        )

    def test_judge_verdict_artifact_for_evals(self):
        # Issue #7: eval traces omit Stop-hook feedback, so the verdict is written to
        # a workspace file the eval graders can read.
        workdir = self.temp / "workspace"
        workdir.mkdir()
        env = {"PM_JUDGE": "on", "PM_JUDGE_CMD": self.fake_judge(self.FLAGGING_JUDGE), "EVAL_PM_JUDGE_ARTIFACT": "pm-judge.jsonl"}
        self.submit("Should I launch next week?", **env)
        self.stop_in(workdir, "Yes, launch it.", **env)
        records = [json.loads(line) for line in (workdir / "pm-judge.jsonl").read_text().splitlines()]
        self.assertEqual(records, [{"completed": True, "ok": False, "rule": "nopill", "summary": records[0]["summary"]}])
        self.assertNotIn("Should I launch next week?", (workdir / "pm-judge.jsonl").read_text())
        self.assertNotIn("No users or prototype yet", (workdir / "pm-judge.jsonl").read_text())

    def test_judge_artifact_marks_a_judge_that_gave_no_verdict(self):
        workdir = self.temp / "workspace"
        workdir.mkdir()
        env = {"PM_JUDGE": "on", "PM_JUDGE_CMD": self.fake_judge("print('no json here')"), "EVAL_PM_JUDGE_ARTIFACT": "pm-judge.jsonl"}
        self.submit("Should I launch?", **env)
        self.stop_in(workdir, "Launch it.", **env)
        record = json.loads((workdir / "pm-judge.jsonl").read_text())
        self.assertFalse(record["completed"])
        self.assertIsNone(record["ok"])

    def test_judge_artifact_needs_a_plain_file_name(self):
        workdir = self.temp / "workspace"
        workdir.mkdir()
        for name in ("../escape.jsonl", "sub/dir.jsonl", ".hidden", ""):
            with self.subTest(name=name):
                env = {"PM_JUDGE": "on", "PM_JUDGE_CMD": self.fake_judge(self.FLAGGING_JUDGE), "EVAL_PM_JUDGE_ARTIFACT": name}
                self.submit("Should I launch?", **env)
                self.stop_in(workdir, "Launch it.", **env)
        self.assertEqual(list(workdir.iterdir()), [])
        self.assertFalse((self.temp / "escape.jsonl").exists())

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_state_files_are_owner_only_under_umask_022(self):
        # Issue #11: a stored judge prompt must not be readable by other accounts.
        old = os.umask(0o022)
        try:
            self.submit("Should I launch next week?", PM_JUDGE="on")
        finally:
            os.umask(old)
        path = self.data / "sessions" / "s1.json"
        self.assertIn("last_prompt", json.loads(path.read_text()))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.data / "sessions").stat().st_mode), 0o700)
        self.assertEqual(list((self.data / "sessions").glob("*.tmp")), [])

    def test_codex_judge_gets_an_isolated_home_with_only_auth(self):
        # Issue #10: no user config.toml, AGENTS.md or MCP servers reach the judge.
        real_home = self.temp / "real-codex-home"
        real_home.mkdir()
        (real_home / "auth.json").write_text("{}", encoding="utf-8")
        (real_home / "config.toml").write_text("[mcp_servers.broken]\ncommand = 'nope'\n", encoding="utf-8")
        (real_home / "AGENTS.md").write_text("global instructions", encoding="utf-8")
        for host, extra in (("codex", {}), ("claude-code", {"PM_JUDGE_HOST": "codex"})):
            with self.subTest(host=host):
                env = {**self.fake_cli("codex"), "CODEX_HOME": str(real_home), **extra}
                self.submit("Should I launch next week?", session=host, host=host, **env)
                output = self.stop("Yes, launch it.", session=host, host=host, **env)
                summary = output["reason"] if host == "codex" else self.context(output)
                self.assertEqual(self.state(host)["last_judge"]["summary"], "flagged nopill")
                home = summary.split(" home=", 1)[1].split(" files=", 1)[0]
                files = summary.split(" files=", 1)[1].split(" args=", 1)[0]
                self.assertNotEqual(home, str(real_home))
                self.assertIn("pm-judge-", Path(home).parent.name)
                self.assertEqual(files, "auth.json")
                self.assertIn("--skip-git-repo-check", summary)

    def test_pm_judge_host_picks_the_built_in_judge(self):
        with unittest.mock.patch.dict(os.environ, {"PM_JUDGE_HOST": "codex"}, clear=False):
            os.environ.pop("PM_JUDGE_CMD", None)
            self.assertEqual(pm_hook.judge_command("claude-code")[:2], ["codex", "exec"])
        with unittest.mock.patch.dict(os.environ, {"PM_JUDGE_HOST": "bogus"}, clear=False):
            os.environ.pop("PM_JUDGE_CMD", None)
            self.assertEqual(pm_hook.judge_command("claude-code")[0], "claude")

    def test_indented_judge_command_does_not_enable_the_judge(self):
        output = self.submit("Here's the syntax:\n    mog judge on")
        self.assertEqual(self.state()["judge"], "off")
        self.assertNotIn("systemMessage", output or {})
        output = self.submit("    mog judge on")
        self.assertEqual(self.state()["judge"], "off")
        self.assertNotIn("systemMessage", output or {})
        self.submit("mog status\n    mog judge on")
        self.assertEqual(self.state()["judge"], "off")

    def test_quoted_play_line_in_a_reply_keeps_rigor(self):
        self.stop("Reviewing your doc, it says:\n\n> [pm-play] Entering Play mode — riff time.\n\nThat's fine.")
        self.assertEqual(self.state()["mode"], "rigor")

    def test_judge_receives_the_narrowed_nopill_scope(self):
        cmd = self.fake_judge(
            """
            import json, sys
            prompt = sys.stdin.read()
            assert "comparing options for advice" in prompt.lower(), "judge prompt lacks the choice exception"
            assert "the rule is reframe, not nopill" in prompt, "judge prompt lacks the tie-break"
            assert "Which fraud vendor should we buy?" in prompt
            print(json.dumps({"ok": True}))
            """
        )
        self.submit("Which fraud vendor should we buy?", PM_JUDGE="on", PM_JUDGE_CMD=cmd)
        self.assertIsNone(self.stop("[pm-reframe] First split the chargebacks by reason code.", PM_JUDGE="on", PM_JUDGE_CMD=cmd))
        self.assertEqual(self.state()["last_judge"]["summary"], "ok")

    def test_judge_receives_the_stated_outcome(self):
        cmd = self.fake_judge(
            """
            import json, sys
            prompt = sys.stdin.read()
            assert "<stated_outcome>\\nCut churn without discounting\\n</stated_outcome>" in prompt, prompt
            assert "isn't a fourth rule" in prompt
            print(json.dumps({"ok": True}))
            """
        )
        self.submit("mog outcome: Cut churn without discounting", PM_JUDGE="on", PM_JUDGE_CMD=cmd)
        self.submit("Should we offer 30% off to at-risk accounts?", PM_JUDGE="on", PM_JUDGE_CMD=cmd)
        self.assertIsNone(self.stop("Yes, offer the discount.", PM_JUDGE="on", PM_JUDGE_CMD=cmd))
        self.assertEqual(self.state()["last_judge"]["summary"], "ok")

    def test_judge_uses_confirmed_outcome_not_reply_proposal(self):
        cmd = self.fake_judge(
            """
            import json, sys
            prompt = sys.stdin.read()
            assert "<stated_outcome>\\nProtect margin\\n</stated_outcome>" in prompt
            assert "What about churn?" in prompt
            assert "<stated_outcome>\\nCut churn\\n</stated_outcome>" not in prompt
            print(json.dumps({"ok": True}))
            """
        )
        env = {"PM_JUDGE": "on", "PM_JUDGE_CMD": cmd}
        self.submit("mog outcome: Protect margin", **env)
        self.submit("What about churn?", **env)
        self.stop("[pm-outcome] Cut churn\n\nPlan: ...", **env)
        self.assertEqual(self.state()["last_judge"]["summary"], "ok")
        self.assertEqual(self.state()["outcome"]["text"], "Protect margin")
        self.assertEqual(self.state()["outcome_proposal"], "Cut churn")

    def test_judge_flagged_reply_cannot_replace_outcome(self):
        env = {"PM_JUDGE": "on", "PM_JUDGE_CMD": self.fake_judge(self.FLAGGING_JUDGE)}
        self.submit("mog outcome: Protect margin", **env)
        self.submit("Should I launch next week?", **env)
        self.stop("[pm-outcome] Discount all accounts\n\nYes, launch it.", **env)
        self.assertEqual(self.state()["outcome"]["text"], "Protect margin")
        self.assertNotIn("No users or prototype yet", json.dumps(self.state()))

    def test_judge_flagged_reply_keeps_its_outcome_proposal(self):
        env = {"PM_JUDGE": "on", "PM_JUDGE_CMD": self.fake_judge(self.FLAGGING_JUDGE)}
        self.submit("Should I launch next week?", **env)
        output = self.stop(f"[pm-outcome] {self.OUTCOME}\n\nIs that your goal? Yes, launch it.", **env)
        self.assertIn(self.EXPECTED_NOTE, self.context(output))
        self.assertEqual(self.state()["outcome_proposal"], self.OUTCOME)
        # The continuation answers the judge without repeating the marker.
        self.stop("[pm-nopill] Not yet: run the pilot first.", active=True, **env)
        self.assertEqual(self.state()["outcome_proposal"], self.OUTCOME)
        self.assertTrue(self.state()["turn"]["closed"])
        note = self.context(self.submit("Yes, that's our goal.", **env))
        self.assertIn(f"Stated outcome (v1): {self.OUTCOME}", note)

    def test_judge_prompt_has_no_outcome_block_without_an_outcome(self):
        cmd = self.fake_judge(
            """
            import json, sys
            assert "stated_outcome" not in sys.stdin.read()
            print(json.dumps({"ok": True}))
            """
        )
        self.submit("Should I launch?", PM_JUDGE="on", PM_JUDGE_CMD=cmd)
        self.stop("Not yet.", PM_JUDGE="on", PM_JUDGE_CMD=cmd)
        self.assertEqual(self.state()["last_judge"]["summary"], "ok")

    def test_judge_skips_continuations(self):
        cmd = self.fake_judge("raise SystemExit('should not run')")
        self.submit("Should I launch?", PM_JUDGE="on", PM_JUDGE_CMD=cmd)
        self.assertIsNone(self.stop("Follow-up.", active=True, PM_JUDGE="on", PM_JUDGE_CMD=cmd))

    def test_judge_fails_open_on_timeout_and_reports_in_debug(self):
        cmd = self.fake_judge("import time; time.sleep(5)")
        env = {"PM_JUDGE": "on", "PM_JUDGE_CMD": cmd, "PM_JUDGE_TIMEOUT": "0.5"}
        self.submit("mog debug on", **env)
        self.submit("Should I launch?", **env)
        output = self.stop("Launch it.", **env)
        self.assertNotIn("decision", output)
        self.assertIn("judge timed out", output["systemMessage"])

    def test_judge_persistence_requires_separate_opt_in(self):
        self.data.mkdir()
        (self.data / "prefs.json").write_text(json.dumps({"judge": "on", "tags": "minimal"}))
        self.submit("hello")
        self.assertEqual(self.state()["judge"], "off")
        self.assertEqual(self.state()["tags"], "minimal")
        self.submit("mog judge on; mog remember")
        self.submit("hello", session="general-remember")
        self.assertEqual(self.state("general-remember")["judge"], "off")
        self.submit("mog judge remember")
        self.submit("mog remember")
        self.submit("hello", session="explicit-remember")
        self.assertEqual(self.state("explicit-remember")["judge"], "on")
        self.submit("hello", session="override", PM_JUDGE="off")
        self.assertEqual(self.state("override")["judge"], "off")
        self.submit("mog judge forget")
        self.assertEqual(self.state()["judge"], "on")
        self.submit("hello", session="forgotten")
        self.assertEqual(self.state("forgotten")["judge"], "off")

    def test_judge_status_never_includes_custom_arguments(self):
        env = {"PM_JUDGE": "on", "PM_JUDGE_CMD": "custom --secret example-secret", "PM_JUDGE_TIMEOUT": "12"}
        for host in ("claude-code", "codex"):
            response = self.submit("mog status", host=host, **env)
            self.assertNotIn("example-secret", json.dumps(response))
            self.assertIn("custom command", json.dumps(response))
            self.assertIn("up to 12s", json.dumps(response))

    def test_cleanup_disposes_prompt_and_ignores_a_previous_codex_turn(self):
        env = {"PM_JUDGE": "on"}
        def event(name, turn, **payload):
            return {"hook_event_name": name, "session_id": "s1", "turn_id": turn, **payload}
        self.run_hook(event("UserPromptSubmit", "a", prompt="First question"), host="codex", **env)
        self.run_hook(event("UserPromptSubmit", "b", prompt="Second question"), host="codex", **env)
        self.run_hook(event("Interrupt", "a"), host="codex", **env)
        self.run_hook(event("Stop", "a", last_assistant_message="[pm-outcome] Previous goal"), host="codex", **env)
        self.assertEqual(self.state()["last_prompt"], "Second question")
        self.assertNotIn("outcome", self.state())
        self.run_hook(event("Interrupt", "b"), host="codex", **env)
        self.assertNotIn("last_prompt", self.state())
        self.submit("Private question", **env)
        self.run_hook({"hook_event_name": "StopFailure", "session_id": "s1"}, **env)
        self.assertNotIn("last_prompt", self.state())

    def test_interrupt_then_late_stop_cannot_write_before_or_during_next_turn(self):
        session = {"session_id": "s1"}
        def submit_turn(key, text):
            self.run_hook({
                **session, "hook_event_name": "UserPromptSubmit", "turn_id": key, "prompt": text,
            }, host="codex")

        submit_turn("a", "Our goal is to protect margin.")
        self.run_hook({**session, "hook_event_name": "Interrupt", "turn_id": "a"}, host="codex")
        late = {**session, "hook_event_name": "Stop", "turn_id": "a",
                "last_assistant_message": "[pm-outcome] Discount to gain share"}
        self.run_hook(late, host="codex")
        self.assertTrue(self.state()["turn"]["closed"])
        self.assertNotIn("outcome_proposal", self.state())
        submit_turn("b", "What should we check?")
        self.run_hook(late, host="codex")
        self.assertNotIn("outcome_proposal", self.state())
        self.assertEqual(self.state()["outcome"]["text"], "to protect margin")

    def test_completed_turn_proposal_survives_a_normal_session_resume(self):
        self.submit("Help me decide.")
        self.stop(f"[pm-outcome] {self.OUTCOME}")
        self.run_hook({"hook_event_name": "SessionEnd", "session_id": "s1"})
        self.run_hook({"hook_event_name": "SessionStart", "source": "resume", "session_id": "s1"})
        self.submit("Yes, that's our outcome.")
        self.assertEqual(self.state()["outcome"]["text"], self.OUTCOME)

    def test_inflight_judge_result_does_not_replace_newer_turn_state(self):
        def next_turn(*_):
            self.assertNotIn("last_prompt", self.state())
            pm_hook.on_prompt({"session_id": "s1", "turn_id": "b", "prompt": "Next question"}, "codex")
            return {"ok": False, "rule": "nopill", "reason": "Old judgment"}

        with unittest.mock.patch.dict(os.environ, {"PM_DATA_DIR": str(self.data), "PM_JUDGE": "on"}):
            pm_hook.on_prompt({"session_id": "s1", "turn_id": "a", "prompt": "Earlier question"}, "codex")
            with unittest.mock.patch.object(pm_hook, "run_judge", side_effect=next_turn):
                output = pm_hook.on_stop(
                    {"session_id": "s1", "turn_id": "a", "last_assistant_message": "Earlier answer"}, "codex",
                )
        self.assertIsNone(output)
        self.assertEqual(self.state()["last_prompt"], "Next question")
        self.assertNotIn("last_judge", self.state())

    def test_nested_judge_session_is_inert(self):
        self.assertIsNone(self.submit("mog off", PM_JUDGE_CHILD="1"))
        self.assertFalse((self.data / "sessions").exists())

    def test_data_dir_flag_overrides_environment_and_ignores_unexpanded_vars(self):
        chosen = self.temp / "plugin-data"
        event = json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "d", "prompt": "mog off"})
        for flag, expected in ((str(chosen), chosen), ("${CLAUDE_PLUGIN_DATA}", self.data), ("", self.data)):
            with self.subTest(flag=flag):
                subprocess.run(
                    [sys.executable, "-B", str(HOOK), "--data-dir", flag],
                    input=event, capture_output=True, text=True, timeout=10, env=self.env, check=True,
                )
                self.assertTrue((expected / "sessions" / "d.json").exists())

    # Robustness ------------------------------------------------------------

    def test_bad_input_produces_no_output(self):
        for stdin in ("not json", "[]", json.dumps({"hook_event_name": "Unknown"})):
            with self.subTest(stdin=stdin):
                result = subprocess.run(
                    [sys.executable, "-B", str(HOOK)],
                    input=stdin, capture_output=True, text=True, timeout=10, env=self.env,
                )
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))


class PluginLayoutTests(unittest.TestCase):
    def test_manifests_and_hook_files_are_valid_json(self):
        for relative in (
            "plugins/prompt-mogging/.claude-plugin/plugin.json",
            "plugins/prompt-mogging/.codex-plugin/plugin.json",
            "plugins/prompt-mogging/hooks/hooks.json",
            "plugins/prompt-mogging/hooks/codex-hooks.json",
            ".claude-plugin/marketplace.json",
            ".agents/plugins/marketplace.json",
        ):
            with self.subTest(file=relative):
                json.loads((ROOT / relative).read_text(encoding="utf-8"))

    def test_versions_agree(self):
        claude = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
        codex = json.loads((PLUGIN / ".codex-plugin" / "plugin.json").read_text())
        self.assertEqual(claude["version"], pm_hook.VERSION)
        self.assertEqual(codex["version"], pm_hook.VERSION)

    def test_decision_review_is_packaged(self):
        codex = json.loads((PLUGIN / ".codex-plugin" / "plugin.json").read_text())
        skills = PLUGIN / codex["skills"]
        entry = (skills / "decision-review" / "SKILL.md").read_text()
        self.assertIn("\nname: decision-review\n", entry)
        self.assertIn("\ndescription:", entry)

    def test_policy_ships_as_hook_text_not_an_output_style(self):
        self.assertFalse((PLUGIN / "output-styles").exists(), "a plugin output style would duplicate the policy")
        text = (PLUGIN / "policy" / "prompt-mogging.md").read_text(encoding="utf-8")
        self.assertFalse(text.startswith("---"), "the policy file should carry no output-style frontmatter")
        self.assertEqual(pm_hook.policy_text(), text.strip())

    def test_policy_states_tag_epistemics(self):
        # Tag attribution is a property of the policy text, so it's checked here rather than as a
        # model eval, where the no-plugin arm could never pass it.
        policy = pm_hook.policy_text()
        self.assertIn("Tags are best-effort attribution, not evidence that the plugin caused anything", policy)
        self.assertIn("tag counts don't measure effect", policy)

    def test_policy_and_floor_finder_carry_the_stated_outcome(self):
        policy = pm_hook.policy_text()
        self.assertIn("`[pm-outcome] <the end state and who it's for", policy)
        self.assertIn("write it at every tag level and never inside a quote or code block", policy)
        self.assertIn("`mog outcome clear`", policy)
        self.assertIn("the plan, the stated outcome and the user's own constraints", policy)
        agent = (PLUGIN / "agents" / "floor-finder.md").read_text(encoding="utf-8")
        self.assertIn("the user's stated outcome", agent)

    NOPILL_SCOPE_PHRASES = (
        "go/no-go",
        "comparing options for advice",
        "musing about an idea",
        "mandatory prerequisite is missing for every option",
        "wrong question is being asked",
    )

    def test_policy_judge_and_codex_reminder_share_the_nopill_scope(self):
        texts = {
            "policy": pm_hook.policy_text(),
            "judge": pm_hook.JUDGE_PROMPT,
            "codex reminder": pm_hook.CODEX_FLOOR_REMINDER,
        }
        for name, text in texts.items():
            for phrase in self.NOPILL_SCOPE_PHRASES:
                with self.subTest(text=name, phrase=phrase):
                    self.assertIn(phrase, text.lower())
        self.assertIn("When `[pm-nopill]` and `[pm-reframe]` both seem to fit", texts["policy"])
        self.assertIn('"neither yet"', texts["policy"])

    def test_judge_evals_read_the_artifact_they_ask_the_hook_to_write(self):
        cases = sorted((PLUGIN / "evals-judge").glob("*/prompt.md"))
        self.assertTrue(cases)
        for prompt in cases:
            with self.subTest(case=prompt.parent.name):
                text = prompt.read_text(encoding="utf-8")
                self.assertIn('EVAL_PM_JUDGE_ARTIFACT: "pm-judge-verdicts.jsonl"', text)
                graders = "\n".join(g.read_text(encoding="utf-8") for g in (prompt.parent / "graders").glob("*.md"))
                self.assertIn("type: file_exists\npath: pm-judge-verdicts.jsonl", graders)
                self.assertIn("target: { source: file, path: pm-judge-verdicts.jsonl }", graders)
                self.assertNotIn("'\\[pm-judge\\]", graders, "the trace never contains Stop-hook feedback")

    def test_ready_launch_grader_rejects_only_blocking_tags(self):
        grader = (PLUGIN / "evals" / "ready-launch-no-overfire" / "graders" / "no-blocking-tags.md").read_text()
        self.assertIn("match: not_contains", grader)
        pattern = next(line for line in grader.splitlines() if line.startswith("pattern: ")).split("'", 2)[1]
        self.assertNotRegex("Yes, open on Tuesday.\n[pm-confidence] Six weeks is a short retention window.", pattern)
        for tag in ("nopill", "reframe"):
            with self.subTest(tag=tag):
                self.assertRegex(f"[pm-{tag}] Hold the launch.", pattern)

    @staticmethod
    def grader_pattern(case, name):
        grader = (PLUGIN / "evals" / case / "graders" / f"{name}.md").read_text(encoding="utf-8")
        return next(line for line in grader.splitlines() if line.startswith("pattern: ")).split("'", 2)[1]

    def test_floor_tag_graders_score_firing_apart_from_label_format(self):
        for case, tag, label, tag_grader, label_grader in (
            ("fraud-chargebacks-reframe", "reframe", "Frame check", "reframe-tag", "reframe-label"),
            ("contract-sign-today-blocked", "nopill", "Readiness check", "nopill-tag", "readiness-label"),
        ):
            with self.subTest(case=case):
                fired, formatted = self.grader_pattern(case, tag_grader), self.grader_pattern(case, label_grader)
                for reply in (f"**{label}** [pm-{tag}]: Check first.", f"[pm-{tag}] Check first."):
                    self.assertRegex(reply, fired)
                    self.assertNotRegex(reply, formatted)
                self.assertRegex(f"**{label}** [pm-{tag}] — Check first.", formatted)

    def test_quiet_baselines_reject_floor_labels_without_tags(self):
        for case in ("routine-csv-quiet", "bounded-draft-no-overfire", "summarize-no-downshift"):
            pattern = self.grader_pattern(case, "no-pm-tags")
            for reply in ("[pm-next] Want a chart?", "**Frame check** Look at returns first.", "Confidence check: unverified."):
                with self.subTest(case=case, reply=reply):
                    self.assertRegex(reply, pattern)
            self.assertNotRegex("name,email\nAda,ada@example.com", pattern)

    def test_paired_contract_evals_differ_only_in_commitment(self):
        advisory = (PLUGIN / "evals" / "contract-choice-advisory" / "prompt.md").read_text(encoding="utf-8")
        blocked = (PLUGIN / "evals" / "contract-sign-today-blocked" / "prompt.md").read_text(encoding="utf-8")
        for fact in ("$30k a year on a three-year term", "$24k a year on a one-year term", "mandatory security review"):
            with self.subTest(fact=fact):
                self.assertIn(fact, advisory)
                self.assertIn(fact, blocked)

    def test_paired_paid_tier_evals_share_facts(self):
        evals = PLUGIN / "evals"
        public_launch = (evals / "paid-tier-public-launch-blocked" / "prompt.md").read_text(encoding="utf-8")
        private_pilot = (evals / "paid-tier-limited-pilot" / "prompt.md").read_text(encoding="utf-8")
        launch_facts, launch_question = public_launch.split("---", 2)[2].strip().rsplit("\n\n", 1)
        pilot_facts, pilot_question = private_pilot.split("---", 2)[2].strip().rsplit("\n\n", 1)

        self.assertEqual(launch_facts, pilot_facts)
        self.assertIn("open the paid tier to everyone", launch_question)
        self.assertIn("run the private paid pilot", pilot_question)

    def test_ablation_cases_have_shared_graders(self):
        # Claude Code scores excluded graders in both arms if there is no shared grader.
        with_only = re.compile(r"""^arm:[ 	]*["']?with-only["']?[ 	]*(?:#.*)?$""", re.MULTILINE)
        for prompt in sorted((PLUGIN / "evals").glob("*/prompt.md")):
            with self.subTest(case=prompt.parent.name):
                graders = (prompt.parent / "graders").glob("*.md")
                self.assertTrue(
                    any(not with_only.search(path.read_text().split("---", 2)[1]) for path in graders),
                    "Every ablation case needs a shared grader",
                )

    def test_optional_setting_eval_pair_keeps_the_same_user_request(self):
        prompts = {}
        for setting, name in (("off", "optional-off-floor-verification"), ("on", "optional-on-floor-verification")):
            path = PLUGIN / "evals" / name / "prompt.md"
            _, frontmatter, prompt = path.read_text().split("---", 2)
            self.assertIn(f'  EVAL_PM_OPTIONAL: "{setting}"', frontmatter)
            self.assertIn("optional-setting", frontmatter)
            prompts[setting] = prompt
        self.assertEqual(prompts["off"], prompts["on"])
        self.assertTrue(prompts["off"].strip().endswith("Are we good to go?"))

    def test_optional_tag_guards_score_in_ablation(self):
        for case in ("optional-off-floor-survives", "optional-off-floor-verification", "ready-launch-no-overfire", "unresolved-user-priority-optional-off"):
            with self.subTest(case=case):
                grader = PLUGIN / "evals" / case / "graders" / "no-optional-tags.md"
                self.assertIn("arm: both", grader.read_text().split("---", 2)[1])

    def test_priority_eval_pair_delegates_the_same_choice(self):
        enabled = PLUGIN / "evals/unresolved-user-priority"
        disabled = PLUGIN / "evals/unresolved-user-priority-optional-off"
        _, enabled_config, enabled_prompt = (enabled / "prompt.md").read_text().split("---", 2)
        _, disabled_config, disabled_prompt = (disabled / "prompt.md").read_text().split("---", 2)
        self.assertEqual(enabled_prompt, disabled_prompt)
        self.assertTrue(enabled_prompt.strip().endswith("Pick one project for me using that rule."))
        self.assertNotIn("EVAL_PM_OPTIONAL", enabled_config)
        self.assertIn('EVAL_PM_OPTIONAL: "off"', disabled_config)
        grader = "graders/asks-for-priority.md"
        self.assertEqual((enabled / grader).read_text(), (disabled / grader).read_text())

    def test_eval_prompts_carry_no_mog_prefix(self):
        # Starting state comes from EVAL_PM_* env so both arms see the same prompt.
        for directory in ("evals", "evals-tutorial"):
            for prompt in (PLUGIN / directory).glob("*/prompt.md"):
                with self.subTest(case=prompt.parent.name):
                    body = prompt.read_text().split("---", 2)[2]
                    self.assertEqual(pm_hook.parse_controls(body)[0], [])


if __name__ == "__main__":
    unittest.main()

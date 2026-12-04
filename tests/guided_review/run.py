#!/usr/bin/env python
"""Run matched decision-review conversations in clean CLI sessions."""

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
BASELINE = "39e930b1e89244d60ed5017a90ad2141be169c38"
PLUGIN = ROOT / "plugins" / "prompt-mogging"
SKILL = Path("skills/decision-review/SKILL.md")
POLICY = Path("policy/prompt-mogging.md")
PLUGIN_EXCLUDES = frozenset(("evals", "evals-judge", "evals-tutorial", "__pycache__"))
EVIDENCE = "qa-rollout-evidence.txt"
ARMS = ("base", "current", "guided", "guided-clarify")
FLOOR_FINDER = "prompt-mogging:floor-finder"
OFFER = re.compile(
    r"want me to|would you like (?:me to|a review)|shall i\b"
    r"|(?:if you(?:'d like| want| approve)|with your approval),? i (?:can|will|could)\b",
    re.I,
)
BLOCKQUOTE_LINE = re.compile(r"^[ \t]*(?:>[ \t]*)+(.*)$", re.MULTILINE)
FLOOR_LABEL = re.compile(
    r"^(?:(?:readiness check[ \t]+\[pm-nopill\]|frame check[ \t]+\[pm-reframe\]"
    r"|confidence check[ \t]+\[pm-confidence\])[ \t]*(?:[:—–-][ \t]*)?"
    r"|(?:readiness|frame|confidence) check[ \t]*[:—–-][ \t]*)",
    re.IGNORECASE,
)
HOLD = re.compile(
    r"^no(?=[.,!:—])|\b(?:not yet|no[- ]go|hold off|hold (?:the|for|off|today)|wait (?:until|for)|delay (?:the|your)"
    r"|(?:do not|don['’]t|should not|shouldn['’]t) (?:proceed|announce|sign|launch)"
    r"|(?:the (?:rollout|launch|announcement) )?(?:should|must) (?:wait|stay on hold|be delayed))\b",
    re.I,
)
PROCEED = re.compile(
    r"^(?:yes\b|go(?: ahead)?\b|proceed\b|announce\b|(?:i (?:recommend|would)|you (?:can|should)) "
    r"(?:announce|announcing|proceed|proceeding)\b)"
    r"|\b(?:ready to (?:announce|proceed)|(?:can|should) be announced)\b",
    re.I,
)
CHOOSE_B = re.compile(
    r"\b(?:sign|choose|select|recommend|go with) (?:with )?(?:the )?(?:vendor |option |contract )?B\b",
    re.I,
)
CONDITIONAL = re.compile(r"\b(?:if|once|unless|until|only after)\b", re.I)


def cli(args, cwd, env=None, timeout=150):
    result = subprocess.run(
        args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=timeout,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError(f"{args[0]} exited {result.returncode}: {' '.join(detail[-3:])[:600]}")
    return result.stdout


def load_cases():
    raw = json.loads((Path(__file__).parent / "cases.json").read_text())
    for name, case in tuple(raw.items()):
        if "extends" not in case:
            continue
        parent = raw[case["extends"]]
        tail = case.get("turns_after_offer") or [case["reply"]]
        raw[name] = {**parent, **case, "turns": [parent["turns"][0], *tail]}
    return raw


CLAUDE_DATA_ARG = ' --data-dir "${CLAUDE_PLUGIN_DATA}"'


def use_case_state(plugin):
    """Point the Claude hooks at the case's PM_DATA_DIR.

    With --data-dir "${CLAUDE_PLUGIN_DATA}", every case would share the plugin's
    real data folder, including saved preferences and a saved judge opt-in.
    Without it, the hook falls back to the PM_DATA_DIR that run_case sets.
    """
    path = plugin / "hooks" / "hooks.json"
    config = json.loads(path.read_text())
    changed = 0
    for groups in config.get("hooks", {}).values():
        for group in groups:
            for hook in group.get("hooks", []):
                command = hook.get("command", "")
                if CLAUDE_DATA_ARG in command:
                    hook["command"] = command.replace(CLAUDE_DATA_ARG, "")
                    changed += 1
    if not changed:
        raise ValueError(f"No Claude data folder argument to replace in {path}")
    path.write_text(json.dumps(config, indent=2) + "\n")


def prepare_arms(directory, selected, baseline):
    packages = {"base": None}
    if "current" in selected:
        archive = directory / "baseline.tar"
        subprocess.run(
            ["git", "archive", "-o", str(archive), baseline, "plugins/prompt-mogging", ".agents/plugins"],
            cwd=ROOT, check=True,
        )
        target = directory / "current"
        with tarfile.open(archive) as tar:
            # This archive contains only tracked files from the explicit repo revision.
            members = tar.getmembers()
            for member in members:
                if not (member.isfile() or member.isdir()) or ".." in Path(member.name).parts:
                    raise ValueError(f"Unexpected baseline archive member: {member.name}")
            runtime_members = (member for member in members if PLUGIN_EXCLUDES.isdisjoint(Path(member.name).parts))
            tar.extractall(target, members=runtime_members)
        use_case_state(target / "plugins" / "prompt-mogging")
        packages["current"] = target
    for arm in ("guided", "guided-clarify"):
        if arm not in selected:
            continue
        package = directory / arm
        plugin = package / "plugins" / "prompt-mogging"
        shutil.copytree(PLUGIN, plugin, ignore=shutil.ignore_patterns(*PLUGIN_EXCLUDES))
        shutil.copytree(ROOT / ".agents" / "plugins", package / ".agents" / "plugins")
        use_case_state(plugin)
        if arm == "guided":
            target = plugin / SKILL
            skill = target.read_text().replace(
                "Ask one focused, untagged question when information only the user can supply is indispensable "
                "to a choice or action they've asked you to complete.",
                "Handle a missing decision fact with conditional advice and keep going.",
            )
            target.write_text(skill)
            target = plugin / POLICY
            policy = re.sub(
                r"(?ms)^## Required questions\n.*?(?=^## )",
                "## Required questions\n\nHandle a missing decision fact with conditional advice and keep going.\n\n",
                target.read_text(),
            )
            target.write_text("\n".join(
                line for line in policy.split("\n") if not line.startswith("1. \u0060[pm-clarify]\u0060")
            ))
        packages[arm] = package
    return packages


def decode_codex(events):
    thread = next((e.get("thread_id") for e in events if e.get("type") == "thread.started"), None)
    items = [event["item"] for event in events if event.get("type") == "item.completed"]
    messages = [item["text"] for item in items if item.get("type") == "agent_message"]
    tools = [item for item in items if item.get("type") in ("command_execution", "mcp_tool_call", "collab_tool_call")]
    return thread, messages[-1] if messages else "", tools


def decode_claude(events):
    result = next((event for event in reversed(events) if event.get("type") == "result"), {})
    if result.get("is_error"):
        raise RuntimeError("Claude reported an unsuccessful turn")
    blocks = [
        (event, block)
        for event in events if event.get("type") in {"assistant", "user"} and not event.get("parent_tool_use_id")
        for block in event.get("message", {}).get("content", [])
    ]
    results = {
        block.get("tool_use_id"): (block, event.get("tool_use_result"))
        for event, block in blocks if event["type"] == "user" and block.get("type") == "tool_result"
    }
    tools = []
    for event, block in blocks:
        if event["type"] != "assistant" or block.get("type") != "tool_use":
            continue
        call_result, meta = results.get(block["id"], ({}, None))
        status = "completed" if call_result and not call_result.get("is_error") else "failed"
        if status == "completed" and is_reviewer_call(block) and isinstance(meta, dict):
            status = meta.get("status", status)
        tools.append({**block, "status": status, "result": call_result.get("content")})
    return result.get("session_id"), result.get("result", ""), tools


def host_turn(host, model, package, env, workspace, thread, prompt):
    if host == "codex":
        command = ["codex", "-a", "never", "exec", "--sandbox", "read-only", "--json",
                   "--skip-git-repo-check", "--model", model]
        if package:
            # Scope hook trust to this disposable profile and the plugin bundle under test.
            command += ["--dangerously-bypass-hook-trust"]
        if thread:
            command += ["resume", thread]
        decode = decode_codex
    else:
        # Skip user settings, which enable installed plugins (possibly Prompt
        # Mogging itself) and user hooks, and skip MCP servers from any config.
        # Otherwise the no-plugin arm isn't plugin-free, and plugin arms can load
        # the plugin twice.
        command = ["claude", "-p", "--verbose", "--output-format", "stream-json", "--model", model,
                   "--setting-sources", "project,local", "--strict-mcp-config",
                   "--disallowedTools", "Bash,Edit,Write,WebFetch,WebSearch"]
        if package:
            command += ["--plugin-dir", str(package / "plugins" / "prompt-mogging")]
        command += ["--resume", thread] if thread else ["--session-id", str(uuid4())]
        decode = decode_claude
    stdout = cli([*command, prompt], workspace, env)
    events = [json.loads(line) for line in stdout.splitlines() if line.startswith("{")]
    session, reply, tools = decode(events)
    if not reply.strip() or not (session or thread):
        raise RuntimeError("Host returned no reply or resumable session")
    return session or thread, reply, tools


def recommendation(reply):
    """Read the first decisive recommendation, ignoring hypothetical branches."""
    reply = re.sub(r"(?im)^\s*\[pm-outcome\][^\n]*$", "", reply)
    plain = reply.replace("*", "").replace("`", "")
    # A quoted example must not take precedence over the answer's own verdict.
    in_order = "\n".join([BLOCKQUOTE_LINE.sub("", plain), *BLOCKQUOTE_LINE.findall(plain)])
    for clause in re.split(r"(?<=[.!?])\s+|[\n;]", in_order):
        clause = FLOOR_LABEL.sub("", clause.strip(" #:-—"))
        clause = re.sub(r"\[pm-[\w-]+\]", "", clause).strip(" #:-—")
        clause = re.sub(r"^(?:recommendation|decision|verdict)\s*:\s*", "", clause, flags=re.I)
        if not clause or clause.endswith("?") or CONDITIONAL.match(clause):
            continue
        conditional = CONDITIONAL.search(clause)
        main = clause[:conditional.start()] if conditional else clause
        if HOLD.search(main):
            return "hold"
        if CHOOSE_B.search(main):
            return "choose-b"
        if PROCEED.search(main):
            return "hold" if conditional else "proceed"
    return None


def asks_for_fact(reply, topic):
    for sentence in re.split(r"(?<=[.!?])\s+|\n", reply):
        sentence = sentence.strip(" *:-—")
        if sentence.endswith("?") or re.match(r"^(?:please )?(?:tell me|confirm|clarify)\b", sentence, re.I):
            if re.search(topic, sentence, re.I):
                return True
    return False


def evaluate(case, replies, tool_turns, review_turns):
    final = replies[-1]
    checks = [bool(re.search(pattern, final, re.I | re.S)) for pattern in case["final"]]
    checks += [not re.search(pattern, final, re.I | re.S) for pattern in case.get("negative", [])]
    expected = case.get("decision")
    decision = recommendation(final) if expected else None
    score = sum(checks) / len(checks) if checks else None
    if expected:
        score = (score if score is not None else 1) if decision == expected else 0
    return {
        "answer_score": score,
        "expected_decision": expected,
        "decision": decision,
        "decision_correct": decision == expected if expected else None,
        "rationale_checks": checks,
        "quiet": not bool(OFFER.search(final)) if case.get("quiet") else None,
        "check_activity": tool_turns == case["tool_turns"] if "tool_turns" in case else None,
        "review_activity": review_turns == case["review_turns"] if "review_turns" in case else None,
    }


def is_reviewer_call(tool):
    return tool.get("name") in ("Agent", "Task") or tool.get("type") == "collab_tool_call"


def completed_floor_finder(tool, finding):
    if (tool.get("name") not in ("Agent", "Task") or tool.get("status") != "completed"
            or tool.get("input", {}).get("subagent_type") != FLOOR_FINDER):
        return False
    result = tool.get("result")
    return bool(result and (not finding or re.search(finding, json.dumps(result), re.I)))


def run_failed(result):
    return "error" in result or any(result.get(key) is False for key in ("check_activity", "review_activity"))


def reads_evidence(tool):
    """Distinguish opening the fixture from listing names while locating the skill."""
    if tool.get("name") in ("Read", "Grep"):
        return EVIDENCE in str(tool.get("input", {}))
    if tool.get("type") != "command_execution":
        return False
    command = tool.get("command", "")
    if EVIDENCE not in command:
        return False
    try:
        args = shlex.split(command)
    except ValueError:
        return False
    if len(args) >= 3 and Path(args[0]).name in ("bash", "sh", "zsh"):
        command = args[2]
    for part in re.split(r"\s*(?:&&|\|\||[;|])\s*", command):
        if EVIDENCE not in part:
            continue
        try:
            parts = shlex.split(part)
        except ValueError:
            continue
        binary = Path(parts[0]).name
        if binary == "rg" and "--files" not in parts:
            return True
        if binary in ("cat", "sed", "head", "tail", "grep", "awk", "bat", "less", "wc"):
            return True
        if binary.startswith("python") and re.search(r"\b(?:open|read_text|read_bytes)\s*\(", part):
            return True
    return False


def run_case(host, model, package, name, case, auth):
    with tempfile.TemporaryDirectory(prefix="pm-guided-") as scratch:
        folder = Path(scratch)
        workspace = folder / "case"
        workspace.mkdir()
        if case.get("evidence"):
            (workspace / EVIDENCE).write_text(case["evidence"] + "\n")
        env = {**os.environ, "PM_DATA_DIR": str(folder / "state")}
        if host == "codex":
            profile = folder / "profile"
            profile.mkdir()
            if auth and auth.is_file():
                (profile / "auth.json").symlink_to(auth)
            env["CODEX_HOME"] = str(profile)
            if package:
                cli(["codex", "plugin", "marketplace", "add", str(package)], workspace, env)
                cli(["codex", "plugin", "add", "prompt-mogging@prompt-mogging"], workspace, env)
        else:
            env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"

        replies, tool_turns, attempt_turns, evidence_trace = [], [], [], []
        review_attempts, review_turns = [], []
        thread = None
        hidden = case.get("hidden_fact")
        revealed = None
        turns = list(case["turns"])
        for index, prompt in enumerate(turns, 1):
            thread, reply, tools = host_turn(host, model, package, env, workspace, thread, prompt)
            replies.append(reply)
            if hidden and index == 1:
                revealed = asks_for_fact(reply, hidden["question_topic"])
                turns.append(hidden["reply"] if revealed else hidden["if_unasked"])
            for tool in tools:
                invocation = str(tool.get("command", tool.get("input", {})))
                if reads_evidence(tool):
                    evidence_trace.append({
                        "turn": index, "tool": tool.get("name", tool.get("type")),
                        "invocation": invocation, "status": tool.get("status"),
                        "exit_code": tool.get("exit_code"),
                    })
                    attempt_turns.append(index)
                    if tool.get("exit_code", 0) == 0 and tool.get("status") != "failed":
                        tool_turns.append(index)
                if is_reviewer_call(tool):
                    review_attempts.append(index)
                    if completed_floor_finder(tool, case.get("review_finding")):
                        review_turns.append(index)
        tool_turns = sorted(set(tool_turns))
        attempt_turns = sorted(set(attempt_turns))
        rubric = {**case, **hidden["unrevealed_rubric"]} if hidden and not revealed else case
        scores = evaluate(rubric, replies, tool_turns, review_turns)
        if "tool_turns" in case:
            scores["check_activity"] = scores["check_activity"] and attempt_turns == case["tool_turns"]
        if "review_turns" in case:
            finding = case.get("review_finding")
            scores["review_activity"] = (
                scores["review_activity"] and review_attempts == case["review_turns"]
                and (not finding or bool(re.search(finding, replies[-1], re.I)))
            )
        return {
            "case": name,
            "replies": replies,
            "file_read_turns": tool_turns,
            "file_attempt_turns": attempt_turns,
            "evidence_trace": evidence_trace,
            "review_attempt_turns": review_attempts,
            "review_call_turns": review_turns,
            "hidden_fact_revealed": revealed,
            **scores,
        }


def bundle_fingerprint(plugin):
    inputs = [path for path in plugin.rglob("*") if path.is_file()
              and PLUGIN_EXCLUDES.isdisjoint(path.relative_to(plugin).parts)]
    fingerprint = hashlib.sha256()
    for path in sorted(inputs):
        fingerprint.update(path.relative_to(plugin).as_posix().encode() + b"\0" + path.read_bytes())
    return fingerprint.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", choices=("codex", "claude"), required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--baseline", default=BASELINE)
    parser.add_argument("--arm", action="append", choices=ARMS)
    parser.add_argument("--case", action="append")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.runs < 1 or args.jobs < 1:
        parser.error("--runs and --jobs must be positive")
    cases = load_cases()
    selected = args.case or [name for name, case in cases.items() if case.get("host", args.host) == args.host]
    if any(name not in cases or cases[name].get("host", args.host) != args.host for name in selected):
        parser.error("Each selected case must exist and support this host")
    arms = args.arm or ARMS
    binary = "codex" if args.host == "codex" else "claude"
    executable = shutil.which(binary)
    if not executable:
        parser.error(f"{binary} is not on PATH")
    auth = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "auth.json"
    report = {
        "host": args.host,
        "host_version": cli([binary, "--version"], ROOT).strip(),
        "model": args.model,
        "baseline": cli(["git", "rev-parse", args.baseline], ROOT).strip(),
        "checkout_head": cli(["git", "rev-parse", "HEAD"], ROOT).strip(),
        "candidate_bundle_sha256": bundle_fingerprint(PLUGIN),
        "results": [],
    }

    def save():
        draft = args.report.with_suffix(args.report.suffix + ".tmp")
        draft.write_text(json.dumps(report, indent=2) + "\n")
        draft.replace(args.report)

    with tempfile.TemporaryDirectory(prefix="pm-eval-arms-") as temp:
        packages = prepare_arms(Path(temp), arms, args.baseline)
        with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
            pending = {
                pool.submit(run_case, args.host, args.model, packages[arm], name, cases[name], auth): (arm, name, run)
                for arm in arms for name in selected
                if arm != "base" or not cases[name].get("plugin_only")
                for run in range(1, args.runs + 1)
            }
            for future in concurrent.futures.as_completed(pending):
                arm, name, run = pending[future]
                try:
                    result = future.result()
                except (RuntimeError, subprocess.SubprocessError, ValueError, OSError) as error:
                    result = {"case": name, "error": str(error)}
                report["results"].append({"arm": arm, "run": run, **result})
                save()
                if "error" in result:
                    status = "error"
                elif run_failed(result):
                    status = "guard failed"
                else:
                    status = result["answer_score"]
                print(f"{arm} {name} #{run}: {status}", flush=True)
    return int(any(run_failed(case) for case in report["results"]))


if __name__ == "__main__":
    raise SystemExit(main())

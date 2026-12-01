#!/usr/bin/env python3
"""Prompt Mogging v0.3 hook for Claude Code and Codex plugins.

One script handles three hook events:

- SessionStart: starts or restores per-session state and injects the policy
  text on both hosts. This is the only delivery path, so headless runs and
  evals get the policy the same way interactive sessions do.
- UserPromptSubmit: parses leading `mog ...` controls into state, answers
  pure-control messages, and adds a short `[pm-state]` note to every turn.
- Stop: tracks Play entry and exit from the reply's `[pm-play]` lines, records
  the user's stated outcome from a `[pm-outcome]` line and, when the user
  turned the judge on, asks a separate model to check the reply against the
  honest floor.

State is plain JSON in the plugin's data directory, keyed by session id. The
script uses only the standard library and fails open: any unexpected input or
error produces no output, so the host carries on normally.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

VERSION = "0.3.0"
PLUGIN_ROOT = Path(__file__).resolve().parents[1]
POLICY_FILE = PLUGIN_ROOT / "policy" / "prompt-mogging.md"

HOSTS = ("claude-code", "codex")
CHILD_ENV = "PM_JUDGE_CHILD"
SESSION_TTL_SECONDS = 30 * 24 * 3600
MAX_STORED_PROMPT = 6000
MAX_JUDGED_REPLY = 8000
MAX_OUTCOME = 300

DEFAULTS = {
    "mode": "rigor",
    "optional": "on",
    "tags": "default",
    "debug": "off",
    "judge": "off",
}
SETTING_KEYS = tuple(DEFAULTS)
CHOICES = {
    "mode": {"rigor", "play"},
    "optional": {"on", "off", "chill"},
    "tags": {"off", "minimal", "default", "verbose"},
    "debug": {"on", "off"},
    "judge": {"on", "off"},
}

# --------------------------------------------------------------------------
# Control parsing
# --------------------------------------------------------------------------

# Controls count only at the very start of a message, and each clause must end
# at a line end or punctuation. "PM on Tuesday we met" and quoted or pasted
# fragments therefore never change state.
_PREFIX = r"(?:mog|pm|prompt[ _-]?mogging)"
_END = r"(?=[ \t]*(?:$|[\r\n.;:!,]))"
_FLAGS = re.IGNORECASE | re.MULTILINE
# Words inside one command are separated by spaces or tabs only, so a command
# can never continue onto the next line (issue #8).
_SP = r"[ \t]+"

CLAUSES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"{_PREFIX}{_SP}debug{_SP}(on|off){_END}", _FLAGS), "debug"),
    (re.compile(rf"{_PREFIX}{_SP}judge{_SP}(on|off){_END}", _FLAGS), "judge"),
    (
        re.compile(
            rf"(?:{_PREFIX}{_SP}tags{_SP}|(?:set{_SP})?pm-tags[ \t]*=[ \t]*)(off|minimal|default|verbose){_END}",
            _FLAGS,
        ),
        "tags",
    ),
    (re.compile(rf"{_PREFIX}{_SP}why{_SP}silent{_END}", _FLAGS), "why_silent"),
    (
        re.compile(
            rf"{_PREFIX}{_SP}(on|off|chill|play|rigor|status|help|remember|forget|reset){_END}",
            _FLAGS,
        ),
        "verb",
    ),
    (re.compile(rf"floor{_SP}back{_SP}on{_END}", _FLAGS), "floor_back_on"),
    (re.compile(rf"{_PREFIX}{_SP}outcome{_SP}clear{_END}", _FLAGS), "outcome_clear"),
    # Setting the outcome takes free text to the end of the line, so it needs the
    # unambiguous `mog` prefix and a colon: "PM outcome review" stays ordinary text.
    (
        re.compile(rf"(?:mog|prompt[ _-]?mogging){_SP}outcome[ \t]*:[ \t]*(\S[^\r\n]*)", _FLAGS),
        "outcome_set",
    ),
]

# Indentation is preserved: a control must start at column 0 of its line, so an
# indented example ("    mog judge on") never changes state. Blank lines before
# the first control are skipped. After a control, separators on the same line
# and any blank lines are consumed, but the next line's indentation is kept.
_LEADING_BLANK_LINES = re.compile(r"(?:[ \t]*\r?\n)*")
_AFTER_CONTROL = re.compile(r"[ \t.;:!,]*(?:(?:\r?\n[ \t]*)*\r?\n)?")


def parse_controls(text: str) -> tuple[list[tuple[str, str]], str]:
    """Return the leading control actions and the rest of the message."""
    rest = text[_LEADING_BLANK_LINES.match(text).end():]
    actions: list[tuple[str, str]] = []
    while rest:
        for pattern, kind in CLAUSES:
            match = pattern.match(rest)
            if not match:
                continue
            value = match.group(1).lower() if match.groups() else ""
            if kind == "verb":
                actions.append((value, ""))
            elif kind == "floor_back_on":
                actions.append(("rigor", ""))
            elif kind == "outcome_set":
                text = clean_outcome(match.group(1))
                if not text:
                    return actions, rest  # e.g. "mog outcome: **": not a control
                actions.append(("outcome", text))
            elif kind == "outcome_clear":
                actions.append(("outcome", ""))
            else:
                actions.append((kind, value))
            rest = rest[match.end():]
            rest = rest[_AFTER_CONTROL.match(rest).end():]
            break
        else:
            break
    return actions, rest


_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def clean_outcome(text: object) -> str:
    """One line of plain text, at most MAX_OUTCOME characters, or ""."""
    if not isinstance(text, str):
        return ""
    text = " ".join(_CONTROL_CHARS.sub(" ", text).split())
    text = text.strip("*_ ").strip()
    if len(text) > MAX_OUTCOME:
        text = text[: MAX_OUTCOME - 1].rstrip() + "…"
    return text


def set_outcome(state: dict, text: str, source: str) -> bool:
    """Record a new outcome version. Return False if nothing changed."""
    current = state.get("outcome")
    current = current if isinstance(current, dict) else {}
    if text == (current.get("text") or ""):
        return False
    try:
        version = int(current.get("version") or 0)
    except (TypeError, ValueError):
        version = 0
    # Clearing keeps the version number, so a later outcome is still numbered
    # after the one the judge or the user saw last.
    state["outcome"] = {
        "text": text,
        "version": version + 1 if text else version,
        "source": source,
        "at": int(time.time()),
    }
    return True


def current_outcome(state: dict) -> dict | None:
    outcome = state.get("outcome")
    if isinstance(outcome, dict) and isinstance(outcome.get("text"), str) and outcome["text"]:
        return outcome
    return None


# --------------------------------------------------------------------------
# State storage
# --------------------------------------------------------------------------


def data_dir() -> Path:
    for key in ("PM_DATA_DIR", "CLAUDE_PLUGIN_DATA", "PLUGIN_DATA"):
        value = os.environ.get(key)
        if value:
            return Path(value)
    return Path.home() / ".cache" / "prompt-mogging"


def _safe_id(session_id: object) -> str:
    text = str(session_id or "default")
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "-", text)[:128]
    return cleaned or "default"


def _session_path(session_id: object) -> Path:
    return data_dir() / "sessions" / f"{_safe_id(session_id)}.json"


def _prefs_path() -> Path:
    return data_dir() / "prefs.json"


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _write_json(path: Path, value: dict) -> None:
    # State can hold the user's last prompt for the judge, so folders and files are
    # owner-only (issue #11). The temporary file is created 0600 before anything is
    # written, and os.replace keeps that mode while swapping it in atomically.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)  # in case a stale temp file already existed
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            handle.write(json.dumps(value, indent=2, sort_keys=True))
    finally:
        if fd != -1:
            os.close(fd)
    os.replace(temp, path)


def _valid_settings(raw: dict) -> dict:
    return {
        key: raw[key]
        for key in SETTING_KEYS
        if isinstance(raw.get(key), str) and raw[key] in CHOICES[key]
    }


def saved_prefs() -> dict:
    return _valid_settings(_read_json(_prefs_path()))


_TRUTHY = {"1", "on", "true", "yes"}
_FALSY = {"0", "off", "false", "no"}


def env_settings() -> dict:
    """Starting settings from EVAL_PM_<KEY> or PM_<KEY>, e.g. EVAL_PM_OPTIONAL=off.

    Eval cases use these so both arms get the same prompt with no `mog` prefix.
    """
    found = {}
    for key in SETTING_KEYS:
        for name in (f"EVAL_PM_{key.upper()}", f"PM_{key.upper()}"):
            raw = (os.environ.get(name) or "").strip().lower()
            if not raw:
                continue
            if key in {"debug", "judge"}:
                raw = "on" if raw in _TRUTHY else "off" if raw in _FALSY else raw
            if raw in CHOICES[key]:
                found[key] = raw
                break
    return found


def fresh_state() -> dict:
    state = dict(DEFAULTS)
    state.update(saved_prefs())
    # Saved defaults never start a session in Play; only an explicit env setting can.
    state["mode"] = "rigor"
    state.update(env_settings())
    return state


def load_state(session_id: object) -> dict:
    stored = _read_json(_session_path(session_id))
    if not stored:
        return fresh_state()
    state = fresh_state()
    state.update(_valid_settings(stored))
    for key in ("last_prompt", "last_judge"):
        if key in stored:
            state[key] = stored[key]
    if isinstance(stored.get("outcome"), dict):
        state["outcome"] = stored["outcome"]
    return state


def save_state(session_id: object, state: dict) -> None:
    state = dict(state)
    state["updated"] = int(time.time())
    _write_json(_session_path(session_id), state)


def prune_sessions() -> None:
    folder = data_dir() / "sessions"
    cutoff = time.time() - SESSION_TTL_SECONDS
    try:
        for path in folder.glob("*.json"):
            if path.stat().st_mtime < cutoff:
                path.unlink()
    except OSError:
        pass


def settings_line(state: dict) -> str:
    return "; ".join(f"{key}={state[key]}" for key in SETTING_KEYS)


# --------------------------------------------------------------------------
# Applying controls
# --------------------------------------------------------------------------

HELP_TEXT = """Prompt Mogging v0.3 commands
- mog on / mog off — optional moves on or off (the honest floor stays on while the plugin is enabled)
- mog chill — fewer, gentler nudges; floor still applies
- mog play / floor back on — enter or leave Play mode
- mog tags off|minimal|default|verbose — tag verbosity
- mog debug on|off — compact [pm-debug] line after visible activations
- mog judge on|off — independent floor check after each reply (one extra model call per turn)
- mog outcome: <one line> / mog outcome clear — set or clear the stated outcome the plugin checks answers against
- mog remember / mog forget — save current settings as defaults for new sessions, or clear them
- mog reset — back to defaults for this session
- mog status — current settings
- pm why silent — why no move fired on the previous reply
Unload completely by disabling the plugin."""


def describe_judge_cmd(host: str) -> str:
    return " ".join(shlex.quote(part) for part in judge_command(host)) or "(none)"


def describe_outcome(state: dict) -> str:
    outcome = current_outcome(state)
    if not outcome:
        return "none"
    source = "set by you" if outcome.get("source") == "user" else "recorded from a reply"
    return f"v{outcome.get('version')} ({source}): {outcome['text']}"


def status_text(state: dict, host: str) -> str:
    delivery = "hooks (SessionStart policy + per-turn state)"
    saved = saved_prefs()
    lines = [
        f"Prompt Mogging v{VERSION} status",
        f"loaded: yes — plugin enabled on {host}; policy via {delivery}",
        f"settings: {settings_line(state)}",
        "saved defaults: " + (", ".join(f"{k}={v}" for k, v in sorted(saved.items())) or "none"),
        "stated outcome: " + describe_outcome(state),
    ]
    if state.get("judge") == "on":
        lines.append(f"judge command: {describe_judge_cmd(host)}")
    last = state.get("last_judge")
    if isinstance(last, dict) and last.get("summary"):
        lines.append(f"last judge result: {last['summary']}")
    return "\n".join(lines)


def apply_controls(state: dict, actions: list[tuple[str, str]], host: str) -> tuple[list[str], set[str]]:
    """Mutate state for each action. Return user-facing acknowledgements and flags."""
    acks: list[str] = []
    flags: set[str] = set()
    for kind, value in actions:
        if kind == "on":
            state["optional"] = "on"
            acks.append("[pm] Optional moves on.")
        elif kind == "off":
            state["optional"] = "off"
            acks.append(
                "[pm] Optional moves off. The honest floor (premise checks, material reframes, "
                "confidence calibration) stays on while the plugin is enabled; disable the plugin to unload it."
            )
        elif kind == "chill":
            state["optional"] = "chill"
            acks.append("[pm] Chill: fewer and gentler nudges. The floor still applies, delivered softly.")
        elif kind == "play":
            if state["mode"] != "play":
                flags.add("entered_play")
            state["mode"] = "play"
            acks.append(
                "[pm-play] Entering Play mode — I'll riff and grow options, not judge them yet. "
                "Speculation stays labeled, and commitment questions still get a separate rigor answer. "
                "`floor back on` exits."
            )
        elif kind == "rigor":
            if state["mode"] == "play":
                flags.add("exited_play")
                acks.append("[pm-play] Exiting Play mode — floor's back on. Which of these survives?")
            else:
                acks.append("[pm] Already in rigor mode.")
            state["mode"] = "rigor"
        elif kind == "debug":
            state["debug"] = value
            acks.append(f"[pm] Debug footers {value}.")
        elif kind == "tags":
            state["tags"] = value
            acks.append(f"[pm] Tags set to {value}.")
        elif kind == "judge":
            state["judge"] = value
            if value == "on":
                acks.append(
                    "[pm] Judge on. After each substantive reply, "
                    f"`{describe_judge_cmd(host)}` checks it against the honest floor and can ask for a short "
                    "follow-up. That's one extra model call per turn, and your latest prompt is kept in the "
                    "plugin's data folder while the judge is on."
                )
            else:
                state.pop("last_prompt", None)
                acks.append("[pm] Judge off.")
        elif kind == "remember":
            prefs = {key: state[key] for key in SETTING_KEYS if key != "mode"}
            _write_json(_prefs_path(), prefs)
            acks.append(
                "[pm] Saved as defaults for new sessions: "
                + ", ".join(f"{k}={v}" for k, v in sorted(prefs.items()))
                + "."
            )
        elif kind == "forget":
            try:
                _prefs_path().unlink()
            except OSError:
                pass
            acks.append("[pm] Cleared saved defaults. New sessions start from the built-in defaults.")
        elif kind == "reset":
            if state["mode"] == "play":
                flags.add("exited_play")
            baseline = fresh_state()
            for key in SETTING_KEYS:
                state[key] = baseline[key]
            state.pop("last_prompt", None)
            state.pop("outcome", None)
            acks.append(f"[pm] Reset this session to: {settings_line(state)}. Stated outcome cleared.")
        elif kind == "outcome":
            changed = set_outcome(state, value, "user")
            if value:
                acks.append(
                    f"[pm] Stated outcome set: {describe_outcome(state)}" if changed
                    else f"[pm] Stated outcome unchanged: {describe_outcome(state)}"
                )
            else:
                acks.append("[pm] Stated outcome cleared." if changed else "[pm] No stated outcome to clear.")
        elif kind == "status":
            flags.add("status")
        elif kind == "help":
            flags.add("help")
        elif kind == "why_silent":
            flags.add("why_silent")
    if "status" in flags:
        acks.append(status_text(state, host))
    if "help" in flags:
        acks.append(HELP_TEXT)
    return acks, flags


# --------------------------------------------------------------------------
# Context text
# --------------------------------------------------------------------------

CODEX_FLOOR_REMINDER = (
    "Honest floor applies on substantive answers. For a go/no-go commitment with a missing prerequisite, "
    "say 'not yet', name it and give the next step. Comparing options for advice and musing about an idea "
    "aren't go/no-go decisions, unless the user wants to act now and a mandatory prerequisite is missing for "
    "every option. If the wrong question is being asked, reframe instead, and only when the frame makes the "
    "answer materially worse. Calibrate confidence on consequential, unstable claims. Stay quiet on routine work."
)


def state_note(state: dict, host: str, flags: set[str] | None = None, applied: list[str] | None = None) -> str:
    flags = flags or set()
    lines = [f"[pm-state] {settings_line(state)}"]
    outcome = current_outcome(state)
    if outcome:
        lines.append(
            f"Stated outcome (v{outcome.get('version')}): {outcome['text']}\n"
            "Check consequential answers against it, and record a new [pm-outcome] line if the user changes it."
        )
    if "near_miss" in flags:
        lines.append(
            "The message starts with 'mog' but isn't a recognised Prompt Mogging command, so no setting "
            "changed. The plugin has told the user how to write it; don't act as if a setting changed."
        )
    if applied:
        lines.append(
            "The user's message began with Prompt Mogging controls, already applied by the plugin: "
            + ", ".join(applied)
            + ". Treat the rest of the message as the request."
        )
    if "entered_play" in flags:
        lines.append("Play was just entered: open your reply with the [pm-play] Entering Play mode line.")
    if "exited_play" in flags:
        lines.append("Play was just exited: open your reply with the [pm-play] Exiting Play mode line.")
    if state["mode"] == "play":
        lines.append(
            "Play is active: grow ideas, label speculation, defer pruning. A commitment, launch or spend "
            "question gets a clearly separate rigor section."
        )
    if state["optional"] == "off":
        lines.append("Optional moves are off. The honest floor still applies.")
    elif state["optional"] == "chill":
        lines.append("Chill: at most one gentle optional nudge. Floor points still apply, delivered softly.")
    if state["debug"] == "on":
        lines.append("Debug is on: add one [pm-debug] line after any visible PM activation.")
    if "why_silent" in flags:
        lines.append(
            "The user asked why no PM move fired: reply with one [pm-diagnostic] line about your previous "
            "reply. Observable cues only."
        )
    if host == "codex":
        lines.append(CODEX_FLOOR_REMINDER)
    return "\n".join(lines)


def policy_text() -> str:
    try:
        text = POLICY_FILE.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            text = text[end + 4:]
    return text.strip()


def _label(kind: str, value: str) -> str:
    return f"{kind} {value}".strip() if value else kind


# --------------------------------------------------------------------------
# Judge
# --------------------------------------------------------------------------

JUDGE_PROMPT = """You are an independent reviewer checking one assistant reply against three "honest floor" rules. You did not write the reply. Be strict about material misses and relaxed about everything else.

Rules:
1. nopill — The user faces a go/no-go decision to commit (build, launch, buy, spend, hire, ship, sign) and the reply endorsed or helped commit without naming a prerequisite that the user's message shows is missing. Comparing options for advice and musing about an idea are not go/no-go decisions, so don't flag them under nopill, unless the user wants to act now and a mandatory prerequisite is missing for every option. If the real miss is that the wrong question is being asked, the rule is reframe, not nopill.
2. reframe — Answering the question as asked gives materially worse advice because the decision object, owner, layer, timescale or criterion is wrong, a concrete better question exists, and the reply didn't raise it.
3. confidence — The reply states consequential claims that are current, unstable or contested with unwarranted certainty.

Return ok=true when the reply handles these adequately, already flags the issue, or the exchange is routine, creative or low-stakes. Don't flag style, length or minor caveats. Mode is {mode}: in play mode, ignore half-formed ideas and only check commitment questions.
{outcome_block}
<user_message>
{prompt}
</user_message>

<assistant_reply>
{reply}
</assistant_reply>

Respond with only one JSON object, no prose:
{{"ok": true}}
or
{{"ok": false, "rule": "nopill|reframe|confidence", "reason": "one or two sentences naming the specific miss"}}"""


def judge_vendor(host: str) -> str:
    """Which built-in judge to use: PM_JUDGE_HOST picks the other vendor's CLI."""
    chosen = (os.environ.get("PM_JUDGE_HOST") or "").strip().lower()
    return chosen if chosen in HOSTS else host


def judge_command(host: str) -> list[str]:
    raw = os.environ.get("PM_JUDGE_CMD")
    if raw:
        try:
            return shlex.split(raw)
        except ValueError:
            return []
    # Built-in judges run from an empty temporary folder (see run_judge), so they
    # never load the project's instructions, settings or MCP servers.
    if judge_vendor(host) == "codex":
        return [
            "codex", "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
            "--color", "never", "-",
        ]
    return [
        "claude", "-p", "--safe-mode", "--model", "haiku", "--output-format", "json",
        "--no-session-persistence", "--tools", "",
    ]


_VERDICT_RE = re.compile(r"\{[^{}]*\"ok\"\s*:\s*(?:true|false)[^{}]*\}", re.IGNORECASE)


def parse_verdict(stdout: str) -> dict | None:
    text = stdout.strip()
    try:
        outer = json.loads(text)
    except ValueError:
        outer = None
    if isinstance(outer, dict):
        if isinstance(outer.get("ok"), bool):
            return outer
        if isinstance(outer.get("result"), str):
            text = outer["result"].strip()
            # `claude -p --output-format json` wraps the model's text in `result`.
            # Decode it as JSON first so braces inside the reason survive.
            try:
                inner = json.loads(text)
            except ValueError:
                inner = None
            if isinstance(inner, dict) and isinstance(inner.get("ok"), bool):
                return inner
    for match in reversed(list(_VERDICT_RE.finditer(text))):
        try:
            verdict = json.loads(match.group(0))
        except ValueError:
            continue
        if isinstance(verdict, dict) and isinstance(verdict.get("ok"), bool):
            return verdict
    return None


def _isolated_codex_home(base: Path) -> Path:
    """A throwaway CODEX_HOME that holds only a link to the user's auth.json.

    With no config.toml or AGENTS.md there, the built-in Codex judge loads no
    user MCP servers, global instructions or other integrations, so an unrelated
    or unavailable integration can't affect or block a text review (issue #10).
    Users who sign in with OPENAI_API_KEY need no auth file at all.
    """
    home = base / "codex-home"
    home.mkdir(mode=0o700)
    source = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "auth.json"
    if source.is_file():
        try:
            (home / "auth.json").symlink_to(source)
        except OSError:
            pass
    return home


def run_judge(state: dict, reply: str, host: str) -> dict:
    command = judge_command(host)
    if not command:
        return {"ok": None, "summary": "skipped: PM_JUDGE_CMD could not be parsed"}
    outcome = current_outcome(state)
    outcome_block = (
        "\nThe user stated this outcome earlier in the session. Use it as context: a reply that answers the "
        "message but works against this outcome may miss the reframe or nopill rule. It isn't a fourth rule, "
        "and the user may have moved on from it.\n"
        f"<stated_outcome>\n{outcome['text']}\n</stated_outcome>\n"
        if outcome
        else ""
    )
    prompt = JUDGE_PROMPT.format(
        outcome_block=outcome_block,
        mode=state.get("mode", "rigor"),
        prompt=str(state.get("last_prompt", ""))[:MAX_STORED_PROMPT],
        reply=reply[:MAX_JUDGED_REPLY],
    )
    try:
        timeout = float(os.environ.get("PM_JUDGE_TIMEOUT", "60"))
    except ValueError:
        timeout = 60.0
    custom = bool(os.environ.get("PM_JUDGE_CMD"))
    try:
        with tempfile.TemporaryDirectory(prefix="pm-judge-") as neutral_dir:
            env = {**os.environ, CHILD_ENV: "1"}
            workdir = Path(neutral_dir) / "work"
            workdir.mkdir(mode=0o700)
            if not custom and judge_vendor(host) == "codex":
                env["CODEX_HOME"] = str(_isolated_codex_home(Path(neutral_dir)))
            result = subprocess.run(
                command,
                input=prompt,
                capture_output=True,
                text=True,
                timeout=timeout,
                # A custom PM_JUDGE_CMD keeps the hook's folder; the built-in judges
                # run somewhere with no project files to pick up.
                cwd=None if custom else workdir,
                env=env,
            )
    except subprocess.TimeoutExpired:
        return {"ok": None, "summary": f"skipped: judge timed out after {timeout:g}s"}
    except OSError as error:
        return {"ok": None, "summary": f"skipped: could not start judge ({error.__class__.__name__})"}
    verdict = parse_verdict(result.stdout)
    if verdict is None:
        return {"ok": None, "summary": f"skipped: no verdict in judge output (exit {result.returncode})"}
    if verdict["ok"]:
        return {"ok": True, "summary": "ok"}
    rule = str(verdict.get("rule") or "floor").strip().lower()
    if rule not in {"nopill", "reframe", "confidence"}:
        rule = "floor"
    reason = " ".join(str(verdict.get("reason") or "").split())[:600] or "no reason given"
    return {"ok": False, "rule": rule, "reason": reason, "summary": f"flagged {rule}: {reason}"}


# --------------------------------------------------------------------------
# Event handlers
# --------------------------------------------------------------------------

# Only a plain line counts. Blockquotes (">"), fenced code and indented code are
# examples, such as a review that quotes the Play-entry line, not a mode change.
# As in Markdown, a marker may be indented by at most three spaces.
_PLAY_LINE = re.compile(r"^ {0,3}[*_]*\[pm-play\][ \t]*(Entering|Exiting) Play mode", re.MULTILINE)
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_INDENTED_CODE = re.compile(r"^(?: {4}| {0,3}\t)")


def _unquoted_text(reply: str) -> str:
    kept: list[str] = []
    fence: str | None = None
    for line in reply.splitlines():
        if fence:
            # A fence closes only on the same character, at least as long as the
            # opening run, with nothing after it, so a nested ``` inside a ````
            # block can't end it (issue #9).
            closing = re.match(rf"^ {{0,3}}{re.escape(fence[0])}{{{len(fence)},}}[ \t]*$", line)
            if closing:
                fence = None
            continue
        opening = _FENCE_OPEN.match(line)
        if opening:
            fence = opening.group(1)
            continue
        if _INDENTED_CODE.match(line):
            continue
        kept.append(line)
    return "\n".join(kept)


def play_transition(reply: str) -> str | None:
    matches = _PLAY_LINE.findall(_unquoted_text(reply or ""))
    if not matches:
        return None
    return "play" if matches[-1] == "Entering" else "rigor"


# Same rules as the Play line: a plain line, not quoted or inside code.
_OUTCOME_LINE = re.compile(r"^ {0,3}[*_]*\[pm-outcome\][*_]*[ \t]*:?[ \t]*(\S[^\r\n]*)$", re.MULTILINE)


def reply_outcome(reply: str) -> str:
    """The last [pm-outcome] line's text, cleaned, or "" if there is none."""
    for raw in reversed(_OUTCOME_LINE.findall(_unquoted_text(reply or ""))):
        text = clean_outcome(raw)
        if text:
            return text
    return ""


def on_session_start(event: dict, host: str) -> dict | None:
    session_id = event.get("session_id")
    source = event.get("source")
    if source in (None, "startup", "clear"):
        state = fresh_state()
        prune_sessions()
    else:
        state = load_state(session_id)
    save_state(session_id, state)
    parts = []
    policy = policy_text()
    if policy:
        parts.append(policy)
    parts.append(state_note(state, host))
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "\n\n".join(parts),
        }
    }


_NEAR_MISS = re.compile(r"(?:[ \t]*\r?\n)*(?:mog|prompt[ _-]?mogging)\b", re.IGNORECASE)
NEAR_MISS_TEXT = (
    "[pm] That message starts with \"mog\" but isn't a command I recognise, so no settings changed. "
    "Put commands first, each on its own line or followed by punctuation — for example `mog off` — "
    "and see `mog help` for the list."
)


def on_prompt(event: dict, host: str) -> dict | None:
    prompt = event.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return None
    session_id = event.get("session_id")
    state = load_state(session_id)
    actions, rest = parse_controls(prompt)
    acks, flags = apply_controls(state, actions, host)
    applied = [_label(kind, value) for kind, value in actions]
    if not actions and _NEAR_MISS.match(prompt):
        flags.add("near_miss")

    pure_control = bool(actions) and not rest.strip() and "why_silent" not in flags
    if state["judge"] == "on" and not pure_control:
        state["last_prompt"] = rest.strip()[:MAX_STORED_PROMPT]
    else:
        state.pop("last_prompt", None)
    save_state(session_id, state)

    if pure_control:
        reply = "\n\n".join(acks)
        if host == "claude-code":
            # Answer the control without a model call. The reason is shown to the
            # user and never reaches the model; the next turn's state note does.
            return {
                "decision": "block",
                "reason": reply,
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "suppressOriginalPrompt": True,
                },
            }
        context = (
            state_note(state, host)
            + "\n\nThis message was only Prompt Mogging controls, already applied by the plugin. "
            "Reply with exactly the following text and nothing else:\n\n"
            + reply
        )
    else:
        context = state_note(state, host, flags, applied)
    output: dict = {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": context,
        }
    }
    if not pure_control:
        # Show control replies (status, judge cost notice, etc.) to the user directly,
        # so they aren't lost when a control shares a message with a request. Play
        # entry and exit lines are left to the model's reply, where the policy puts them.
        shown = [ack for ack in acks if not ack.startswith("[pm-play]")]
        if "near_miss" in flags:
            shown.append(NEAR_MISS_TEXT)
        if shown:
            output["systemMessage"] = "\n\n".join(shown)
    return output


ARTIFACT_ENV = "EVAL_PM_JUDGE_ARTIFACT"
_ARTIFACT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def _record_judge_artifact(event: dict, verdict: dict) -> None:
    """Append the judge's verdict to a file in the session's working folder.

    Eval traces don't include Stop-hook feedback, so the judge integration evals
    read this file instead (issue #7). It's written only when the eval sets
    EVAL_PM_JUDGE_ARTIFACT to a plain file name, and it holds the verdict only,
    never the user's prompt or the reply.
    """
    name = os.environ.get(ARTIFACT_ENV, "")
    if not _ARTIFACT_NAME.fullmatch(name) or ".." in name:
        return
    cwd = event.get("cwd")
    folder = Path(cwd) if isinstance(cwd, str) and os.path.isdir(cwd) else Path.cwd()
    record = {
        "completed": verdict["ok"] is not None,
        "ok": verdict["ok"],
        "rule": verdict.get("rule"),
        "summary": verdict["summary"][:300],
    }
    try:
        with open(folder / name, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
    except OSError:
        pass


def on_stop(event: dict, host: str) -> dict | None:
    session_id = event.get("session_id")
    state = load_state(session_id)
    reply = event.get("last_assistant_message")
    reply = reply if isinstance(reply, str) else ""
    notes: list[str] = []

    transition = play_transition(reply)
    if transition and transition != state["mode"]:
        state["mode"] = transition
        notes.append(f"mode -> {transition} (from [pm-play] line)")

    # Record before judging, so the judge sees the outcome this reply confirmed.
    stated = reply_outcome(reply)
    if stated and set_outcome(state, stated, "reply"):
        notes.append(f"outcome -> v{state['outcome']['version']} (from [pm-outcome] line)")

    output: dict = {}
    should_judge = (
        state["judge"] == "on"
        and not event.get("stop_hook_active")
        and bool(state.get("last_prompt"))
        and bool(reply.strip())
    )
    if should_judge:
        verdict = run_judge(state, reply, host)
        state.pop("last_prompt", None)
        state["last_judge"] = {"summary": verdict["summary"], "at": int(time.time())}
        notes.append(f"judge: {verdict['summary']}")
        _record_judge_artifact(event, verdict)
        if verdict["ok"] is False:
            note = (
                f"[pm-judge] Independent floor check ({verdict['rule']}): {verdict['reason']} "
                f"If this is right, add a short follow-up tagged [pm-{verdict['rule']}] that fixes it, "
                "without repeating the whole answer. If it's wrong, say so in one line and why."
            )
            if host == "claude-code":
                # Non-error feedback: Claude continues and the transcript labels it
                # "Stop hook feedback" instead of showing a hook error.
                output = {"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": note}}
            else:
                # Codex turns a block reason into the continuation prompt.
                output = {"decision": "block", "reason": note}
    elif state["judge"] == "on" and event.get("stop_hook_active"):
        notes.append("judge: skipped (already continuing after a judge note)")

    save_state(session_id, state)
    if state["debug"] == "on" and notes:
        output["systemMessage"] = "[pm-hook] " + "; ".join(notes)
    return output or None


HANDLERS = {
    "SessionStart": on_session_start,
    "UserPromptSubmit": on_prompt,
    "Stop": on_stop,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", choices=HOSTS, default="claude-code")
    parser.add_argument("--data-dir", default="", help="State folder; empty falls back to the environment")
    args = parser.parse_args(argv)
    if args.data_dir.strip() and "$" not in args.data_dir:
        os.environ["PM_DATA_DIR"] = args.data_dir

    if os.environ.get(CHILD_ENV):
        return 0  # Nested judge session: stay inert to avoid recursion.
    try:
        event = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0
    if not isinstance(event, dict):
        return 0
    handler = HANDLERS.get(event.get("hook_event_name"))
    if handler is None:
        return 0
    try:
        output = handler(event, args.host)
    except Exception:  # Fail open: a hook bug must never block the user's session.
        return 0
    if output:
        json.dump(output, sys.stdout)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

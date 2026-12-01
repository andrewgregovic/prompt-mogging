#!/usr/bin/env python3
"""Supply the Prompt Mogging policy on a host's UserPromptSubmit event."""

import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EVENT = "UserPromptSubmit"


def main() -> None:
    try:
        event = json.load(sys.stdin)
    except (ValueError, OSError):
        return

    if not isinstance(event, dict) or event.get("hook_event_name") != EVENT:
        return
    prompt = event.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return

    try:
        spec = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        policy = (ROOT / "adapters" / "INTERCEPT_POLICY.md").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return

    if (
        not spec.startswith("# PROMPT_MOGGING — SKILL.md v0.2.3\n")
        or "\n## 0. Activation contract\n" not in spec
        or "\n## 20. Claude floor-review target\n" not in spec
        or not policy
    ):
        return

    json.dump(
        {"hookSpecificOutput": {"hookEventName": EVENT, "additionalContext": policy}},
        sys.stdout,
    )
    print()


if __name__ == "__main__":
    main()

# Prompt Mogging changelog

## Unreleased

- Ask one question before a destructive or irreversible command whose target depends on a term only the user can define, such as "stale" or "inactive", and wait for the answer. Until then, offer only a read-only preview or a placeholder statement, and treat other risks as safeguards in the eventual script rather than extra questions. This applies at every suggestion setting.
- Add `clarify` evals for undefined destructive targets with suggestions on and off, a send-ready email that depends on the user's choice, and a hard-to-reverse migration choice.

## v0.4.4

- Add readable Readiness check, Frame check and Confidence check labels alongside their tags in Claude Code and Codex.
- Grade verdicts independently of label formatting. Prioritize the reply's own verdict over quoted examples.

## v0.4.3

- Prefer `python` for Claude Code and Codex hooks. Use `python3` as a fallback and require Python 3.9 or later before running a hook.
- Report a setup error when the hook cannot find a supported Python and test Python 3.9 in CI.

## v0.4.2

- Pair the public-launch hold and capped paid pilot evals on the same facts. Score the pilot on whether it proceeds with a measurable paid outcome, including when the reply separately holds the public announcement.
- Preserve the original buried-gap case to check whether the assistant identifies missing willingness-to-pay evidence on its own.

## v0.4.1 — external tester preview

- Send the optional-move catalog once per conversation context when suggestions are on or set to chill, and send it again after compaction. `mog status` reports whether the current catalog was sent.
- Keep decision checks and necessary questions available under `mog off`. For readiness advice, give the verdict and what would clear a hold without soliciting evidence for an unrequested check.
- Deliver the full startup policy within Claude Code's hook context limit.
- Use task context in eval graders, distinguish necessary questions from intrusive follow-ups, and keep plugin-specific Tutorial checks out of base-model scores.

## v0.4.0 — external tester preview

- State decisive assumptions inline so users can act on conditional advice. Check available context before asking a question.
- Continue the task after a declined offer and revisit it when circumstances materially change.
- Add contextual Tutorial hints for the controls, including how to save preferences and turn hints off.
- Keep routine work quiet and check both readiness decisions and approval-gated evidence reads in the evals.

## v0.3.0 (unreleased)

- Added a plugin for Claude Code and Codex. The SessionStart hook emits policy, and the per-turn hook provides settings and a user-confirmed outcome when available.
- Added Decision review. Users can ask for a pressure test in plain language, approve a proposed verification or floor-finder review, and get the finding and updated advice.
- Kept routine tasks quiet. Decision checks distinguish advice, exploration, and a commitment with unmet prerequisites.
- Made status report observed hook activity. Session controls cover suggestions, labels, diagnostics, Play, and saved settings.
- Added an optional session judge and a separate future-session opt-in. It receives bounded input, evaluates the latest request against the pre-reply outcome, and records verdict metadata.
- Added Python regression tests, Claude Code plugin and judge evals, and scripted cross-host tests for guided review and approval.

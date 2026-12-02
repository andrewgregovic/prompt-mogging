# Prompt Mogging changelog

## v0.3.0 (unreleased)

- Added a plugin for Claude Code and Codex. The SessionStart hook emits policy, and the per-turn hook provides settings and a user-confirmed outcome when available.
- Added Decision review. Users can ask for a pressure test in plain language, approve a proposed verification or floor-finder review, and get the finding and updated advice.
- Kept routine tasks quiet. Decision checks distinguish advice, exploration, and a commitment with unmet prerequisites.
- Made status report observed hook activity. Session controls cover suggestions, labels, diagnostics, Play, and saved settings.
- Added an optional session judge and a separate future-session opt-in. It receives bounded input, evaluates the latest request against the pre-reply outcome, and records verdict metadata.
- Added Python regression tests, Claude Code plugin and judge evals, and scripted cross-host tests for guided review and approval.

# Archived: Prompt Mogging v0.2.3

These files made up the v0.2.3 release and its local adapters. v0.3 replaced them with the plugin in `plugins/prompt-mogging/`, so nothing here is loaded, built or tested anymore. Paths below this folder match where each file used to live in the repository.

| Path | What it was | Replaced by |
|---|---|---|
| `DISPATCHER_STUB.md` | Short stub pasted into custom instructions to load `SKILL.md` | The plugin's `SessionStart` hook, which injects `plugins/prompt-mogging/policy/prompt-mogging.md` |
| `adapters/`, `scripts/prompt_mogging_hook.py`, `tests/test_prompt_mogging_hook.py` | Opt-in `UserPromptSubmit` hook for Claude Code and Codex, with its compact policy and tests | `plugins/prompt-mogging/scripts/pm_hook.py` |
| `dist/`, `scripts/build_agent_skill.py`, `scripts/build_release.py` | Agent-skill package and release-pack build | Plugin marketplaces (`.claude-plugin/`, `.agents/plugins/`) |
| `scripts/validate_release.py` | CI check of v0.2.3 release artifacts | `tests/test_pm_plugin_hook.py` and `claude plugin validate` |
| `deprecated/NATIVE_CORE.md` | Tombstone for the v0.1.x native core, retired in v0.2.3 | — |
| `BUILD_MANIFEST.md`, `PATCH_NOTES.md`, `TUTORIAL.md`, `CLAUDE_REVIEW_PROMPT_v0_2_3.md` | v0.2.3 release notes, tutorial and review prompt | `README.md`, `CHANGELOG.md` |

`SKILL.md` (the v0.2.3 design spec) and `ACCEPTANCE_TESTS.md` stay at the repository root, because v0.3's README and eval cases still refer to them.

The scripts here resolve paths from their old locations, so they won't run correctly from this folder.

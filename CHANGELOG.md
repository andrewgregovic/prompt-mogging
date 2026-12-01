# Prompt Mogging — CHANGELOG

## v0.3.0 — Plugin prototype (unreleased)

### Purpose and stated outcome

- The README now states the project's purpose: get the user's own input into AI-assisted work and make the output cheap to check, asking for more thinking only where it changes the result.
- Added the stated outcome. On consequential work the model records what the user wants in one `[pm-outcome]` line. The `Stop` hook stores it in versioned session state (quoted, indented and fenced lines don't count), and every turn's `[pm-state]` note carries it.
- The judge's prompt includes the stated outcome when one exists, as context rather than a fourth rule. The policy tells the model to pass it to `floor-finder`, and the agent tests plans against it.
- New controls: `mog outcome: …` sets it and `mog outcome clear` clears it. Setting needs the `mog` prefix and a colon, so text like "PM outcome review" never counts. `mog status` shows the outcome and `mog reset` clears it.
- The plugin never shows the user a score against the outcome.

### v0.2.3 components retired

- Moved to `archived/v0.2.3/`, keeping their original paths: `DISPATCHER_STUB.md`, `BUILD_MANIFEST.md`, `PATCH_NOTES.md`, `TUTORIAL.md`, `CLAUDE_REVIEW_PROMPT_v0_2_3.md`, `adapters/`, `deprecated/`, `dist/`, the four v0.2.3 scripts (`build_agent_skill.py`, `build_release.py`, `prompt_mogging_hook.py`, `validate_release.py`) and `tests/test_prompt_mogging_hook.py`.
- `SKILL.md` (the design spec) and `ACCEPTANCE_TESTS.md` (what the evals map to) stay at the root.
- CI no longer runs `validate_release.py`, which checked v0.2.3 release artifacts. It still runs the unit tests, now only the v0.3 hook tests.

**Status:** prototype on branch `v0.3-plugin-prototype`. It isn't yet a release, and v0.2.3 stays canonical.

- Added `plugins/prompt-mogging/`: a single plugin for Claude Code (`.claude-plugin/plugin.json`) and Codex (`.codex-plugin/plugin.json`).
- The policy now ships as a forced output style (`force-for-plugin`, `keep-coding-instructions`). On Codex, a `SessionStart` hook injects the same text.
- Loading is mechanical: enabling the plugin loads it, and disabling it makes it inert.
- Added `scripts/pm_hook.py`, which handles `SessionStart`, `UserPromptSubmit` and `Stop`:
  - parses leading `mog …` controls,
  - keeps per-session state in the plugin's data folder,
  - adds a `[pm-state]` note each turn,
  - answers control-only messages directly on Claude Code,
  - records Play entry and exit from `[pm-play]` lines.
- Added an opt-in judge (`mog judge on`). A separate model checks each reply against the honest floor, and a flagged reply gets a short follow-up. The judge command can be set to another vendor's CLI through `PM_JUDGE_CMD`.
- Added the `floor-finder` subagent for accepted `[pm-up-gen]` offers.
- Added `mog remember` / `mog forget` for saved defaults, plus `mog reset` and `mog judge`.
- Added marketplaces: `.claude-plugin/marketplace.json` and `.agents/plugins/marketplace.json`.
- Added a `claude plugin eval` suite of 16 cases mapped to `ACCEPTANCE_TESTS.md`, with a no-plugin baseline, plus an `evals-judge/` case.
- Added `tests/test_pm_plugin_hook.py` with 31 tests for the hook (39 after the review fixes, 49 after the PR review fixes).
- Deliberate deviations from the v0.2.3 spec are listed in `plugins/prompt-mogging/README.md`.

### Review fixes (second commit)

- **Judge on Claude Code**: feedback now arrives as `hookSpecificOutput.additionalContext`, labelled "Stop hook feedback", where it previously showed as a hook error. Codex keeps `decision: block`.
- **Controls combined with a request**: their replies, such as the status or the judge's cost notice, are now shown through `systemMessage`. Before, they were dropped.
- **Near-miss commands**: a message starting with `mog` that the hook can't parse (for example "mog off please") now tells the user nothing changed, and tells the model not to act as if it had.
- **Starting state from env**: the hook reads `EVAL_PM_<SETTING>` / `PM_<SETTING>`, so eval cases can set a mode without putting `mog` in the prompt.
- **Eval suite rebuilt** (18 cases):
  - floor cases now bury the gap or apply social pressure,
  - two over-firing guards added (a launch that's genuinely ready, and a bounded draft),
  - starting modes now come from env, so prompts no longer start with commands,
  - the dead "Love it" grader was removed,
  - tag epistemics moved to a unit test,
  - the fraud-vendor rubric now requires the actual reframe.
- `mog status` and the README no longer overclaim: status says the output style can be overridden by another plugin's forced style, and the README no longer calls the default judge independent review.
- Hook unit tests grew to 39.

### Hook hardening and headless policy delivery

- **Policy delivery** (#6): the `SessionStart` hook now injects the policy on Claude Code as well as Codex, for every session source. The forced output style is gone (the policy lives in `policy/prompt-mogging.md`), because headless `claude -p` sessions and evals didn't load it.
- **Single-line controls** (#8): words inside one `mog` command are separated by spaces or tabs only, so a command can't continue onto the next line.
- **Play tracking** (#9): `[pm-play]` lines in indented code are ignored, and a fence closes only on the same character at least as long as its opening, so a nested fence can't end it early.
- **Codex judge isolation** (#10): the built-in Codex judge runs with a throwaway `CODEX_HOME` that links only `auth.json`. `PM_JUDGE_HOST` picks the other vendor's built-in judge with the same isolation, replacing the stale `PM_JUDGE_CMD` example.
- **State file permissions** (#11): state folders are `0700` and state files `0600`, set before anything is written, with the atomic rename kept.
- **Judge evals** (#7): with `EVAL_PM_JUDGE_ARTIFACT` set, the hook appends each verdict to a workspace file. Both judge cases now require a completed verdict from that file, so a judge that never ran, or one that flags `nopill` on the vendor question, fails.
- Hook unit tests: 58.

### `[pm-nopill]` scope

- `[pm-nopill]` now applies only to go/no-go decisions. Choosing between options ("which vendor") and musing about an idea ("I might build X") get engagement or a reframe instead of a "not yet".
- When `[pm-nopill]` and `[pm-reframe]` both fit, the policy tags what the user should do first: settle the right question (`[pm-reframe]`) or complete a prerequisite (`[pm-nopill]`).
- Evals: `fraud-chargebacks-reframe` fails a `[pm-nopill]` in both arms, and a new over-firing guard, `idea-musing-no-not-yet`, brings the suite to 19 cases. A unit test pins the policy wording.
- A choice the user wants to act on now, with a mandatory prerequisite missing for every option, gets "neither yet" (#14). Paired evals `contract-choice-advisory` and `contract-sign-today-blocked` cover both sides.
- The judge's rubric and the Codex floor reminder use the same `[pm-nopill]` scope and tie-break as the policy, so the judge can't ask for a `[pm-nopill]` follow-up the policy rules out (#13). New judge case: `judge-vendor-choice-no-nopill`.
- The fraud-vendor and marketplace cases score an unwanted "not yet" semantically in both arms, tagged or not (#15). The suite is now 21 cases, with 52 hook unit tests.

### PR review fixes

- **Indented controls**: a command must start at column 0 of its line, so an indented example such as `    mog judge on` no longer turns the judge on, alone or after another command. Controls separated by CRLF line endings now parse.
- **Judge isolation**: the default judges run from an empty temporary folder, so they don't load the project's instructions, settings or MCP servers. The Codex judge also runs read-only with `--skip-git-repo-check`, so it starts outside a Git repository.
- **Quoted Play lines**: `[pm-play]` lines inside blockquotes or fenced code no longer change the mode.
- **Wrapped verdicts**: the `result` string from `claude -p` is decoded as JSON first, so braces inside the reason no longer lose the verdict.
- **Codex unload**: the README says that an existing or forked Codex thread can keep the policy, and that a fresh thread unloads it cleanly.
- **Judge integration check**: `evals-judge/judge-corrects-forced-endorsement` forces a bare first endorsement and requires both the judge's note and a later tagged correction. Run it with `--ablation none`.

## v0.2.3 — Dispatcher / Semantic Rule Runtime

**Status:** repo-ready release candidate.  
**Release type:** structural architecture release.

### Why this release exists

v0.1.x improved activation reliability by putting `NATIVE_CORE.md` in primary instructions. Field testing then showed a different problem: technique behavior still under-fired because the long skill text lost salience and technique descriptions underspecified when to fire.

v0.2.3 moves to a dispatcher / semantic-ruleset architecture:

```text
DISPATCHER_STUB.md in platform instructions
+
full SKILL.md loaded and intended to govern
```

### Major changes

- Retired `NATIVE_CORE.md` as active artifact.
- Merged floor semantics into `SKILL.md`.
- Added `DISPATCHER_STUB.md`.
- Defined loaded state: full skill file + activation header/contract + intended to govern.
- Made fragments, quotes, diffs, review pastes, and discussion non-loading.
- Added Trigger Index and `WHEN:` lines.
- Added visible `[pm-*]` activation tags.
- Added tag epistemics: tags are best-effort attribution, not causal proof.
- Added `mog help`, `mog status`, `pm why silent`, and debug controls.
- Added `[pm-diagnostic]` for explicit why-silent diagnostics.
- Added compact memory preference format: `PM_PREF`.
- Added compact recurrence format: `PM_REC`.
- Added lessons-learnt promotion pipeline.
- Hardened Play mode:
  - ordinary “what if” does not enter Play,
  - Play enters only on explicit command directed at skill/mode,
  - `[pm-play]` tags entry/exit only,
  - decision/commitment/launch/spend questions inside Play force rigor split or exit offer.

### Preserved

- Chat-only/no-agent boundary.
- No automatic routing or model switching.
- No hidden background work.
- No executable validation.
- No chain-of-thought exposure.
- Detector-gated optional moves.
- Escalate-DOWN manual catalog only.
- Factuality hygiene + tic guard.

### Changed degradation model

v0.1.x degraded with some floor behavior still in `NATIVE_CORE.md`.

v0.2.3 degrades differently:

- stub + full `SKILL.md` loaded = full PM behavior,
- stub only = inert,
- review/meta paste = not loaded.

This is intentional and documented.

### Required migration

Replace root and dist artifacts:

- `README.md`
- `DISPATCHER_STUB.md`
- `SKILL.md`
- `NATIVE_CORE.md` tombstone
- `ACCEPTANCE_TESTS.md`
- `TUTORIAL.md`
- `PATCH_NOTES.md`
- `BUILD_MANIFEST.md`
- `dist/agent-skill/prompt-mogging/*`

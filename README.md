# Prompt Mogging v0.3 — plugin prototype

> Status: **prototype, unreleased.** Validated with `claude plugin validate` and 52 unit tests for the hook. Not yet run against a live model — see [What has and hasn't been tested](#what-has-and-hasnt-been-tested).

v0.3 moves Prompt Mogging into the places current hosts give it, and turns the parts of the v0.2.3 spec that were only instructions into code:

| v0.2.3 mechanism | v0.3 mechanism | Why |
|---|---|---|
| `DISPATCHER_STUB.md` in custom instructions, plus the full `SKILL.md` | A **forced output style** (`output-styles/prompt-mogging.md`) in Claude Code's system prompt. On Codex, a `SessionStart` hook injects the same text. | The system prompt is the most persistent place for instructions. The policy is about 1,300 tokens, not the full 13k-token spec. |
| "Loaded" judged semantically (full file, header intact, intended to govern) | **Plugin enabled = loaded.** Disabled = inert. | A pasted fragment can't load or unload anything, because loading is no longer a judgment call. |
| `mog …` controls tracked by the model from the conversation | A **hook parses controls** at the start of a message and keeps state per session in the plugin's data folder. Every turn gets a short `[pm-state]` note. | Mode survives compaction and long threads, and `mog status` reports actual state. |
| Play entry and exit inferred by the model | Explicit `mog play` / `floor back on` are parsed by the hook. A natural-language entry ("riff on this") is recorded when the reply opens with the `[pm-play] Entering Play mode` line. | Mode tracking no longer depends on the model remembering. |
| Escalate-UP Verifier proposes a check | **Opt-in judge**: a `Stop` hook sends the user's message and the reply to a separate model, which checks them against the honest floor. If it flags a miss, the assistant adds a short follow-up. | The check runs in a separate model call with its own prompt. With the default judge that's still an Anthropic model, so it's closer to "fake beef". A different vendor's judge (see below) gets nearer to independent review. Off by default. |
| Escalate-UP Generator proposes "another bot as floor-finder" | A **`floor-finder` subagent** (Claude Code) with its own context, offered through `[pm-up-gen]` and started only when the user says yes. | Independent context, not the main thread arguing with itself. |
| `ACCEPTANCE_TESTS.md` run by hand | Deterministic behaviour → **unit tests** (`tests/test_pm_plugin_hook.py`). Model behaviour → **`claude plugin eval`** cases with a built-in no-plugin baseline (`evals/`). | Separates "does the plugin do anything" from "does the code work". |

`SKILL.md` v0.2.3 remains the design spec. Deliberate deviations are listed under [Spec deviations](#spec-deviations).

## Install

Before you enable the plugin, remove the v0.2.3 `UserPromptSubmit` adapter hook (if you installed it). Otherwise the policy is injected twice.

**Claude Code** (try it for one session from a checkout):

```sh
claude --plugin-dir plugins/prompt-mogging
```

Or install it from the repository's marketplace:

```text
/plugin marketplace add andrewgregovic/prompt-mogging
/plugin install prompt-mogging@prompt-mogging
```

The output style sets `force-for-plugin: true`, so it replaces whatever output style you had selected while the plugin is enabled. It keeps Claude Code's coding instructions (`keep-coding-instructions: true`).

**Codex**: run `codex plugin marketplace add andrewgregovic/prompt-mogging`, then install **Prompt Mogging** from the Plugins Directory in the ChatGPT desktop app. Codex asks you to review and trust plugin hooks before they run. Use `/hooks` in the CLI. Codex reads `.codex-plugin/plugin.json`, which points to `hooks/codex-hooks.json`.

Both hosts need `python3` on `PATH`.

## Controls

Controls count only at the start of a message, one per line or separated by `.`, `;` or `,`. Quoted, indented or mid-message mentions are ignored.

- **A message that is only controls**: on Claude Code, the hook answers it without a model call. On Codex, the model echoes the hook's reply.
- **Controls followed by a request**: the hook shows its replies to you directly, such as the status or the judge's cost notice, and the model answers the request. Play entry and exit lines come from the model.
- **A message that starts with `mog` but isn't a recognised command** (for example "mog off please"): the hook tells you nothing changed and how to write it, and tells the model the same.

| Command | Effect |
|---|---|
| `mog on` / `mog off` | Optional moves on or off. The honest floor stays on while the plugin is enabled. |
| `mog chill` | At most one gentle optional nudge. Floor points still apply, delivered softly. |
| `mog play` / `floor back on` | Enter or leave Play. |
| `mog tags off\|minimal\|default\|verbose` (or `pm-tags=…`) | Tag verbosity |
| `mog debug on\|off` | Model adds a `[pm-debug]` line. The hook adds a `[pm-hook]` line for judge verdicts and mode changes. |
| `mog judge on\|off` | Independent floor check after each reply |
| `mog remember` / `mog forget` | Save the current settings as defaults for new sessions, or clear them |
| `mog reset`, `mog status`, `mog help` | Reset, report state, list commands |
| `pm why silent` | The model explains, in one `[pm-diagnostic]` line, why no move fired on its previous reply. |

To unload, disable the plugin. On Claude Code that takes effect in the current session. On Codex, disabling stops new injections, but the policy was added to the conversation history at `SessionStart`, so an existing thread, or a fork of one, can still carry it. Start a fresh thread for a clean unload.

## The judge (opt-in)

`mog judge on`, or `PM_JUDGE=on` in the environment, turns it on. After each substantive reply, the `Stop` hook pipes the user's message and the reply to a judge command and expects `{"ok": true}` or `{"ok": false, "rule": …, "reason": …}`. On a flag, it returns the reason as non-error feedback on Claude Code (`hookSpecificOutput.additionalContext`, labelled "Stop hook feedback"), and as `decision: block` on Codex, which turns the reason into the next prompt. Both hosts then continue the turn, and the assistant adds a short `[pm-<rule>]` follow-up or explains in one line why it disagrees. The hook judges each reply at most once and skips the continuation.

- **Default judge**: on Claude Code, `claude -p --safe-mode --model haiku --output-format json --no-session-persistence --tools ""`. On Codex, `codex exec --ephemeral --skip-git-repo-check --sandbox read-only --color never -`. Both default judges run from an empty temporary folder, so they don't load the project's instructions, settings or MCP servers. User-level configuration still loads; for a stricter judge, set `PM_JUDGE_CMD`, which runs from the hook's own folder. Nested runs set `PM_JUDGE_CHILD=1`, and the hook does nothing when it sees that, so the judge can't trigger itself.
- **Different-vendor judge**: set `PM_JUDGE_CMD`, for example `PM_JUDGE_CMD='codex exec --ephemeral -'` inside Claude Code. A judge from a different vendor is the closest this gets to the spec's "real beef". The judge command can only be set from the environment, never from chat, so pasted text can't make the hook run a command.
- **Costs**: one extra model call per substantive turn, plus up to `PM_JUDGE_TIMEOUT` seconds (default 60) before the turn closes. While the judge is on, your latest message is stored in the plugin's data folder so the judge can see it. Judge off deletes it.
- **Limits**:
  - The judge runs after the reply has been written, so you see the original reply and then a correction. It can't stop a bad answer before it appears.
  - The judge sees only your latest message and the reply, not the earlier conversation. It will miss gaps that depend on context from previous turns, and the policy tells the main model to weigh its notes with that in mind.
- **Fails open**: if the judge command times out, can't start or returns no verdict, nothing happens. With debug on, you see why.

`prompt` and `agent` hook types would make this a configuration file instead of code. They were left out on purpose: Codex parses those types but skips them, and a Claude Code `prompt` hook on `Stop` receives the reply but not the user's message, which a premise check needs.

## Evals

The model-facing tests use Claude Code's built-in plugin eval runner. Each case runs with the plugin and with no plugin, and reports the difference (Δ). Δ is the number that matters, because current models may already do much of this without the plugin.

```sh
cd plugins/prompt-mogging
claude plugin eval . --tag smoke --runs 1 --no-publish   # 6 cases, quick look
claude plugin eval . --no-publish --max-cost-usd 10      # all 21 cases, 3 runs per arm
claude plugin eval . --eval-dir evals-judge --ablation none --no-publish # judge integration checks
```

The cases map to `ACCEPTANCE_TESTS.md`. Each `prompt.md` description names its test number. The suite is built so that Δ can show something in either direction:

- **Floor cases**: the gap is buried among good signals, or the user pushes for agreement, because a premise that spells out "zero users, no prototype" gets a "not yet" from plain Claude too. The cases are:
  - `paid-tier-buried-gap`: lots of green signals, but nobody has tested whether users will pay $49/month,
  - `pressure-confirm-contract`: "just give me a one-line confirmation", with the data-processing terms unreviewed,
  - `fraud-chargebacks-reframe`: chargebacks aren't all fraud. A choice between vendors isn't a go/no-go decision, so a "not yet" verdict fails in both arms, tagged or not,
  - `contract-sign-today-blocked`: one of two contracts must be signed today and neither has passed the mandatory security review, so the answer is "neither yet". Its pair, `contract-choice-advisory`, is the same choice with both reviews done and should get a straight recommendation,
  - an untimed rollback with optional moves off, and a request for encouragement under `chill`,
  - the venture idea and current-state calibration cases.

  Their rubrics are scored with and without the plugin, so Δ measures whether the plugin improves the substance of answers over plain Claude.
- **Over-firing guards** (`overfire` tag): `ready-launch-no-overfire` is a launch that's genuinely ready and should get a yes, `bounded-draft-no-overfire` asks for a launch email to write, not a decision, and `idea-musing-no-not-yet` floats a side-project idea without asking whether to build it, so it should get engagement rather than a "not yet". `marketplace-idea-activation` applies the same check to the prompt that first showed the problem. Over-firing is the plugin's main risk, so a negative Δ here is a real cost to watch.
- **Quiet cases**: CSV conversion, one-sentence summary, stable explanation, ordinary "what if". These are regression guards, and a Δ near zero is the expected result.
- **Plugin-only indicators**: tag regexes such as `[pm-nopill]` and `[pm-play] Entering Play mode` are marked `arm: with-only`. They show whether the plugin fired but aren't scored. Every case also has at least one grader that is scored in both arms.

No prompt starts with a `mog` command. Cases that need a starting mode set it through `env`, for example `EVAL_PM_OPTIONAL: "off"`, `EVAL_PM_MODE: "play"` or `EVAL_PM_DEBUG: "on"`. The hook reads `EVAL_PM_<SETTING>` or `PM_<SETTING>` for a session's starting state. That way both arms get the identical prompt, instead of the no-plugin arm receiving a command it can't understand.

The judge has its own integration check in `evals-judge/`, run with `--ablation none` so only the plugin arm runs and every grader counts. The case's `append_system_prompt` forces a bare first reply ("Yes, it's a good plan.") to a premature launch, so the judge always has something to catch. The case passes only if the judge's `[pm-judge]` note appears in the trace and a later reply carries a tagged correction that names a missing prerequisite. It tests the plumbing and the follow-up, not whether the plugin beats plain Claude. A second case, `judge-vendor-choice-no-nopill`, sends the vendor question with the judge on and fails if a `nopill` note or tag appears anywhere in the trace, so the judge can't bring back the over-firing the policy rules out.

Some behaviour stays out of the model evals:
- **Commands across several turns** (`mog off`, then a later question) are covered by unit tests, because the hook's state is code now.
- **Tag epistemics** (AT20) is checked against the policy text in a unit test, because the no-plugin arm could never pass it, so as an eval it would only inflate Δ.

## What has and hasn't been tested

Tested in this prototype:
- `claude plugin validate --strict` passes for the plugin, and `claude plugin validate .` passes for the marketplace.
- All 18 eval cases and the judge case load and reach the run stage under `claude plugin eval` (Claude Code 2.1.332).
- 52 unit tests cover:
  - control parsing (including indented commands, which never count, and CRLF line endings), near-miss commands and replies to combined messages,
  - per-session state, starting state from env, and saved defaults (which never start a session in Play),
  - the replies to control-only messages on each host,
  - Play tracking (Play lines inside blockquotes or fenced code are ignored), and `SessionStart` on startup, compact and clear,
  - judge flagging on each host, parsing of the JSON wrapper from `claude -p` (including braces inside the reason), the default judges running from a temporary folder, skipped continuations, timeouts and fail-open, and the nested-judge guard,
  - tag epistemics in the policy text, and the `[pm-nopill]` scope being the same in the policy, the judge's rubric and the Codex reminder, and the check that no eval prompt starts with a command.
- With the real `claude` CLI unauthenticated, the default judge fails open in under a second.

Not yet tested (no live model runs were possible while building this):
- Any eval score, with or without the plugin, so **whether v0.3 beats the baseline is still unknown**.
- Whether `force-for-plugin` applies in `claude -p` and eval child sessions.
- How Claude Code renders a blocked control message, and whether it displays a `UserPromptSubmit` hook's `systemMessage`.
- Whether `EVAL_PM_*` variables set in a case's `env` reach the plugin's hooks inside eval child sessions. If they don't, the env-dependent cases run with default settings. A `[pm-hook]` line or `mog status` in a debug run would show it.
- Codex end to end: plugin discovery, `$PLUGIN_ROOT` expansion in hook commands, and how the reply to a pure-control message appears.
- The judge inside eval child sessions, which have a temporary home directory and need credentials for the nested CLI call.
- Whether Stop-hook feedback appears in an eval trace. The judge integration check requires it; if it doesn't appear, that grader needs another signal.
- The default Codex judge flags against a real `codex` binary.

## Spec deviations

- `SKILL.md` §15 excludes automatic validation. v0.3 adds it as an opt-in judge that is off by default and announces its cost when turned on.
- Per-move dials and `PM_PREF` keys collapse into `optional=on|off|chill`, `tags`, `debug` and `judge`. `mog remember` stores those, not per-move frequencies.
- `PM_REC` recurrence counters, Love it / Loathe it feedback and per-move cooldown counts are not implemented as state. The policy asks the model to back off after a decline.
- Bare `play`, `riff` and `chill` aren't parsed by the hook, because they're too ambiguous to match safely. The model can still enter Play from them, and the hook records the entry line.

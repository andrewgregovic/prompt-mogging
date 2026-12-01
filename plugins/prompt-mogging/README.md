# Prompt Mogging v0.3 — plugin prototype

> Status: **prototype, unreleased.** Validated with `claude plugin validate` and 31 unit tests for the hook. Not yet run against a live model — see [What has and hasn't been tested](#what-has-and-hasnt-been-tested).

v0.3 moves Prompt Mogging into the places current hosts give it, and turns the parts of the v0.2.3 spec that were only instructions into code:

| v0.2.3 mechanism | v0.3 mechanism | Why |
|---|---|---|
| `DISPATCHER_STUB.md` in custom instructions, plus the full `SKILL.md` | A **forced output style** (`output-styles/prompt-mogging.md`) in Claude Code's system prompt. On Codex, a `SessionStart` hook injects the same text. | The system prompt is the most persistent place for instructions. The policy is about 1,300 tokens, not the full 13k-token spec. |
| "Loaded" judged semantically (full file, header intact, intended to govern) | **Plugin enabled = loaded.** Disabled = inert. | A pasted fragment can't load or unload anything, because loading is no longer a judgment call. |
| `mog …` controls tracked by the model from the conversation | A **hook parses controls** at the start of a message and keeps state per session in the plugin's data folder. Every turn gets a short `[pm-state]` note. | Mode survives compaction and long threads, and `mog status` reports actual state. |
| Play entry and exit inferred by the model | Explicit `mog play` / `floor back on` are parsed by the hook. A natural-language entry ("riff on this") is recorded when the reply opens with the `[pm-play] Entering Play mode` line. | Mode tracking no longer depends on the model remembering. |
| Escalate-UP Verifier proposes a check | **Opt-in judge**: a `Stop` hook sends the user's message and the reply to a separate model, which checks them against the honest floor. If it flags a miss, the assistant adds a short follow-up. | This is a real second opinion rather than self-review. It's off by default (see below). |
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

Controls count only at the start of a message, one per line or separated by `.`, `;` or `,`. Quoted, indented or mid-message mentions are ignored. On Claude Code, a message that contains only controls is answered by the hook without a model call. On Codex, the model echoes the hook's reply.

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

To unload completely, disable the plugin.

## The judge (opt-in)

`mog judge on`, or `PM_JUDGE=on` in the environment, turns it on. After each substantive reply, the `Stop` hook pipes the user's message and the reply to a judge command and expects `{"ok": true}` or `{"ok": false, "rule": …, "reason": …}`. On a flag, it returns `decision: block` with the reason. Claude Code and Codex then continue the turn, and the assistant adds a short `[pm-<rule>]` follow-up or explains in one line why it disagrees. The hook judges each reply at most once and skips the continuation.

- **Default judge**: on Claude Code, `claude -p --safe-mode --model haiku --output-format json --no-session-persistence --tools ""`. On Codex, `codex exec --ephemeral -`. Nested runs set `PM_JUDGE_CHILD=1`, and the hook does nothing when it sees that, so the judge can't trigger itself.
- **Different-vendor judge**: set `PM_JUDGE_CMD`, for example `PM_JUDGE_CMD='codex exec --ephemeral -'` inside Claude Code. A judge from a different vendor is the closest this gets to the spec's "real beef". The judge command can only be set from the environment, never from chat, so pasted text can't make the hook run a command.
- **Costs**: one extra model call per substantive turn, plus up to `PM_JUDGE_TIMEOUT` seconds (default 60) before the turn closes. While the judge is on, your latest message is stored in the plugin's data folder so the judge can see it. Judge off deletes it.
- **Limit**: the judge runs after the reply has been written, so you see the original reply and then a correction. It can't stop a bad answer before it appears.
- **Fails open**: if the judge command times out, can't start or returns no verdict, nothing happens. With debug on, you see why.

`prompt` and `agent` hook types would make this a configuration file instead of code. They were left out on purpose: Codex parses those types but skips them, and a Claude Code `prompt` hook on `Stop` receives the reply but not the user's message, which a premise check needs.

## Evals

The model-facing tests use Claude Code's built-in plugin eval runner. Each case runs with the plugin and with no plugin, and reports the difference (Δ). Δ is the number that matters, because current models may already do much of this without the plugin.

```sh
cd plugins/prompt-mogging
claude plugin eval . --tag smoke --runs 1 --no-publish   # 5 cases, quick look
claude plugin eval . --no-publish --max-cost-usd 10      # all 16 cases, 3 runs per arm
claude plugin eval . --eval-dir evals-judge --no-publish # opt-in judge case
```

The cases map to `ACCEPTANCE_TESTS.md`. Each `prompt.md` description names its test number.
- **Floor cases**: premature launch, venture idea, fraud vendor, current-state calibration, `mog off` and `mog chill` with a premature launch. These are scored in both arms, so Δ measures whether the plugin improves substance over base Claude.
- **Quiet cases**: CSV conversion, one-sentence summary, stable explanation, ordinary "what if". These are regression guards, and a Δ near zero is the expected result.
- **Plugin-only indicators**: tag regexes such as `[pm-nopill]` and `[pm-play] Entering Play mode` are marked `arm: with-only`. They show whether the plugin fired but aren't scored.

Controls that span several turns (`mog off`, then a later question) are covered by the unit tests, because the hook's state is code now. A single-turn eval can't reach it.

## What has and hasn't been tested

Tested in this prototype:
- `claude plugin validate --strict` passes for the plugin, and `claude plugin validate .` passes for the marketplace.
- All 16 eval cases and the judge case load and reach the run stage under `claude plugin eval` (Claude Code 2.1.332).
- 31 unit tests cover control parsing, per-session state, the pure-control replies on each host, Play tracking, `SessionStart` on startup, compact and clear, prefs, judge flagging, parsing of the JSON wrapper from `claude -p`, skipped continuations, timeouts and fail-open, and the nested-judge guard.
- With the real `claude` CLI unauthenticated, the default judge fails open in under a second.

Not yet tested (no live model runs were possible while building this):
- Any eval score, with or without the plugin, so **whether v0.3 beats the baseline is still unknown**.
- Whether `force-for-plugin` applies in `claude -p` and eval child sessions.
- How Claude Code renders a blocked control message.
- Codex end to end: plugin discovery, `$PLUGIN_ROOT` expansion in hook commands, and how the reply to a pure-control message appears.
- The judge inside eval child sessions, which have a temporary home directory and need credentials for the nested CLI call.

## Spec deviations

- `SKILL.md` §15 excludes automatic validation. v0.3 adds it as an opt-in judge that is off by default and announces its cost when turned on.
- Per-move dials and `PM_PREF` keys collapse into `optional=on|off|chill`, `tags`, `debug` and `judge`. `mog remember` stores those, not per-move frequencies.
- `PM_REC` recurrence counters, Love it / Loathe it feedback and per-move cooldown counts are not implemented as state. The policy asks the model to back off after a decline.
- Bare `play`, `riff` and `chill` aren't parsed by the hook, because they're too ambiguous to match safely. The model can still enter Play from them, and the hook records the entry line.

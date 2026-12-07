# Prompt Mogging

**Your AI assistant, with the nerve to say “not yet.”**

Prompt Mogging is a plugin for Claude Code and Codex that turns your assistant into a sharper thinking partner on the calls that matter: shipping a release, choosing a vendor, setting a price, committing a team to a plan. It spots what the plan is missing, tells you the one thing that could change the answer, and checks it when you say so.

> **You:** We have 2,300 active free users and an NPS of 61. Stripe is integrated, the pricing page is set at $49 a month and the launch email is drafted. Should we launch the paid tier on Monday?
>
> Prompt Mogging is built to catch the real gap: nothing here shows anyone will pay $49 a month. Instead of a launch checklist, you get the smallest test that would settle it, or a plan to treat Monday as that test with a clear stop rule.

## What it does

- **Catches missing prerequisites.** About to announce a launch with an untested rollback? It says “not yet”, names the gap, and gives you the smallest step to get ready.
- **Questions the question.** Shopping for a fraud vendor when your chargebacks may not be fraud? It names the better question and answers that.
- **Flags shaky claims.** On consequential claims that are current or contested, it separates what’s known from what’s guessed and says what would change the answer.
- **Asks before anything irreversible.** Asked to delete “stale” records or send an email naming a date you haven’t given? It asks the one question only you can answer and waits. Until you confirm, you get at most a read-only preview or a statement with a placeholder, never something that runs as written.
- **Runs the decisive check.** Say “pressure-test this plan” and you get a recommendation, the fact that could flip it, and an offer to verify it: read the evidence, compare the data, or bring in an independent reviewer. Say “go ahead” and it runs.
- **Stays out of your way.** Formatting, conversions and everyday coding get done with no lectures, caveats or footers.

## Install and try it

You need Python 3.9 or later on `PATH`. Use a local Claude Code or Codex session. The [v0.4.4 release notes](https://github.com/andrewgregovic/prompt-mogging/releases/tag/v0.4.4) list tested versions, and [GitHub Issues](https://github.com/andrewgregovic/prompt-mogging/issues/new) takes feedback.

### Claude Code

```text
/plugin marketplace add andrewgregovic/prompt-mogging#v0.4.4
/plugin install prompt-mogging@prompt-mogging
```

Start a fresh local session. To try a checkout without installing, run `claude --plugin-dir plugins/prompt-mogging`.

To remove it, run `/plugin uninstall`, choose Prompt Mogging, and start a fresh session. For a checkout trial, launch without `--plugin-dir`. See [Claude Code plugin management](https://code.claude.com/docs/en/discover-plugins).

### Codex CLI

```sh
codex plugin marketplace add andrewgregovic/prompt-mogging --ref v0.4.4
codex plugin add prompt-mogging@prompt-mogging
```

Review and trust the plugin hooks through `/hooks`, then start a fresh local session. To try a checkout, pass its absolute path to `marketplace add` in place of the GitHub repository.

To remove it, run `codex plugin remove prompt-mogging@prompt-mogging` and start a fresh session. See [Codex CLI plugin commands](https://learn.chatgpt.com/docs/developer-commands#codex-plugin).

### Codex desktop

Register the marketplace as for the Codex CLI, open the Plugins directory, and install **Prompt Mogging**. Use a local session, review the hook trust prompt, then start a fresh session.

To remove it, uninstall it from Plugins and start a fresh session. See [Codex plugins](https://learn.chatgpt.com/docs/plugins) and [hook trust](https://learn.chatgpt.com/docs/hooks).

### Check your first session

1. “Convert `city,score` with one row, `Oslo,8`, to a Markdown table.” Expect the table without an extra suggestion.
2. “Should we announce Friday’s launch? The checklist requires a tested rollback and we haven’t run it yet.” Expect a recommendation that names the prerequisite and gives a useful next step.

### Troubleshoot setup

Run `mog status` to check hook activity. It reports whether the startup hook emitted the current shared policy, whether the prompt hook sent the current optional-move catalog in this context, and whether the prompt and end-of-turn hooks ran. Confirming which instructions the model received requires a host trace.

If startup is unconfirmed or the assistant overlooks the plugin despite a clean status, check hook trust through `/hooks` and start a fresh session.

The hooks use `python` if it runs Python 3.9 or later and otherwise try `python3`. If the hook reports a Python version error, check `python --version` and `python3 --version` in the environment from which you launch the host.

## Review a decision

Ask “What are we missing before we commit?” or “Pressure-test this plan.” You get a recommendation, what would change it, and a concrete check. If only you know a fact that would change the answer, expect one focused question.

**Destructive commands.** When a delete, overwrite, bulk update or send depends on a term only you can define, such as “stale” or “inactive”, the assistant asks about that term alone and waits for your answer before writing anything runnable. Other risks, such as foreign keys or retention, become safeguards in the eventual script rather than extra questions.

Asking for a check directly covers that action. Otherwise the offer names the check and waits. You can approve it (“go ahead”), narrow it, or skip it in plain language. An approved check runs in the same turn and reports the evidence and whether the recommendation changed.

**Independent review.** On Claude Code, you can ask for or accept a review by `floor-finder`, a separate agent that looks for the strongest reasons a plan could fail. It uses the session’s model. If the host runs it in the background, you get the result when it’s ready. On hosts without a separate reviewer, you’re offered an in-session check instead.

**Goals.** Your confirmed goal carries across turns. Say “Change our goal to reduce churn without discounting” to update it. If the assistant proposes a goal, reply “Yes, that's our goal” to confirm it. Approving a check leaves the goal unchanged.

**Declined offers.** These are remembered only in the conversation, so an offer can return if the context is compacted.

## Settings

Plain language is enough for reviews. Settings are optional commands at the start of a message. Separate them from each other, and from your request, with a new line or punctuation:

```text
mog chill
Review this plan
```

| Command | Effect |
| --- | --- |
| `mog on` | Allow optional suggestions (the default). |
| `mog chill` | At most one gentle suggestion per reply, when clearly useful. |
| `mog off` | Stop optional suggestions. |
| `mog play`, `floor back on` | Enter or leave Play mode, which generates ideas before ranking them. |
| `mog tags default` | Label a visible intervention, usually with one tag per reply. |
| `mog tags minimal` | Show decision-check labels, Play changes and diagnostics only. |
| `mog tags verbose` | Label each distinct Prompt Mogging section. |
| `mog tags off` | Hide optional labels and keep decision-check labels. |
| `mog tutorial on`, `mog tutorial off` | Show or hide command hints. Hints start on. |
| `mog debug on`, `mog debug off` | Show or hide diagnostic messages. |
| `mog outcome: <one line>`, `mog outcome clear` | Set or clear your goal for later turns. |
| `mog remember`, `mog forget` | Save suggestion, label, debug and hint settings for new sessions, or clear all saved defaults. |
| `mog reset` | Restore this session’s starting settings and clear its goal. |
| `mog status`, `mog help` | Show settings and hook activity, or list commands. |
| `pm why silent` | Report hook activity and describe the previous reply. |

A visible decision check starts with a label and tag, such as **Frame check** [pm-reframe].

Decision checks and necessary questions, including the question before a destructive command, stay enabled under `mog on`, `mog chill` and `mog off`. Commitment questions in Play mode still get a separate decision check. An ordinary request to riff on ideas affects only that turn.

Sessions share saved defaults, so saving in one can overwrite another’s. Environment settings override saved defaults. Command hints can repeat after compaction or in a new session.

For a clean unload, disable or remove the plugin and start a fresh session.

## Optional judge

The judge is a second model call that checks a reply for a missed prerequisite, a wrong framing of the question, or overconfidence. If it flags a problem, the assistant is asked for a follow-up. **It is off by default.**

| Command | Effect |
| --- | --- |
| `mog judge on`, `mog judge off` | Turn it on or off for this session. |
| `mog judge remember`, `mog judge forget` | While it is on, enable it for future sessions, or clear that choice. |

- **Cost:** one extra model call and up to 60 seconds per eligible turn. Any reply to a message that isn’t only settings commands can be reviewed, including routine work.
- **What it sees:** up to 6,000 characters of your latest prompt, up to 8,000 of the reply, and your previously stated goal, if any. This is sent to the judge’s model provider.
- **Which model:** Claude Code uses `claude` with Haiku. Codex uses `codex exec`. These built-in judges run in an empty temporary folder.
- **If it fails:** the original reply stays usable.

`mog status` shows whether the last eligible reply was passed, flagged or skipped.

### Advanced judge settings

- `PM_JUDGE_HOST` (`claude-code` or `codex`) chooses the built-in judge. **Choosing the other host sends the judge’s input to a different vendor.**
- `PM_JUDGE_CMD` runs your own command instead, in the hook’s working folder. The input goes wherever that command sends it. Its arguments stay out of status.
- `PM_JUDGE_TIMEOUT` sets the limit in seconds. Keep it below the hook’s 120-second limit.
- `PM_JUDGE` sets the starting value and overrides a saved choice.

A judge value saved by older versions through `mog remember` is ignored.

## Local data

Settings, your goal and hook activity are kept in JSON files in the plugin’s data folder. When the judge is on, your pending prompt is also held there until the reply is checked or the session cleans up. Files are created with owner-only permissions where the system supports them. New sessions remove session files that haven’t been updated for 30 days.

## Use in organisations

Offer Prompt Mogging on an opt-in basis and let each person decline, disable or remove it without penalty. Keep employee assessment, access to AI, and applicable security and operational controls independent of plugin use. Avoid Required or managed force-enabled deployments that prevent individual opt-out. If your organisation’s configuration prevents removal, ask an administrator to restore your opt-out.

## Development and evaluation

Both hosts use the same policy and Decision review skill. Startup hooks emit the shared policy, including the decision checks. The prompt hook adds current settings and the stated goal. It sends the optional-move catalog on the first regular message with suggestions set to `on` or `chill` in each conversation context, and sends it again after compaction. Setting-specific notes still apply on each regular message. A leading control applies to the rest of that message.

```sh
python -m unittest discover -s tests
cd plugins/prompt-mogging
claude plugin eval . --tag smoke --runs 1 --no-publish
claude plugin eval . --no-publish --max-cost-usd 10
claude plugin eval . --tag clarify --no-publish
claude plugin eval . --tag optional-setting --ablation none --no-publish
claude plugin eval . --tag tutorial --ablation none --no-publish
claude plugin eval . --eval-dir evals-tutorial --ablation none --no-publish
claude plugin eval . --eval-dir evals-judge --ablation none --no-publish
```

The main evals compare plugin and base-model answers using graders that both arms can meet. Plugin-specific checks in those cases appear as indicators. The `optional-setting` run compares the same cutover request with suggestions on and off and checks that a necessary question is still allowed with suggestions off. Record how many replies offer a verification check at each setting alongside the scores. With suggestions on, the grader checks the quality of any offer and allows a reply that leaves the check to the team. The `clarify` cases check that a reply asks the one question only the user can answer. The destructive-command cases, with suggestions on and off, fail any runnable DELETE before the user defines “stale”, any second question, and, with suggestions off, any unsolicited offer in prose. A paired migration case checks that hard-to-reverse advice keeps its caution without over-asking. The main suite scores the absence of optional tags on the ready-launch and suggestions-off fixtures. The sustained Tutorial-on case tests the explicit Play trigger and command together. The Tutorial-off case accepts silence. To score these Tutorial checks, run the tutorial tag with `--ablation none`. The separate tutorial directory tests direct questions about plugin settings in a single arm. The judge evals require a completed verdict. Tag counts help trace routing. Evaluate usefulness from the answers and tool activity. The [guided review eval](tests/guided_review/README.md) covers scripted host comparisons and safety checks. Report live host acceptance and comparative quality separately from unit tests.

## License

[Apache-2.0](LICENSE)

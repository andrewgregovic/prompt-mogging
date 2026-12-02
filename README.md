# Prompt Mogging

Prompt Mogging helps you pressure-test consequential decisions and find the smallest check that could change the answer. Ask in plain language. For example, “Pressure-test this rollout before we announce the date.” If the assistant offers to check one claim or ask a reviewer, say “go ahead” and it runs that step in the same turn. Routine work stays quiet.

Use Prompt Mogging if it helps you get better results from AI or practise habits you can use on your own. Whether those habits transfer to professional coding-agent work is still an open question. You can start without reading this guide.

Organisations should offer Prompt Mogging on an opt-in basis and let each person decline, disable, or remove it without penalty. Keep employee assessment, access to AI, and applicable security and operational controls independent of plugin use. Avoid Required or managed force-enabled deployments that prevent individual opt-out. If your organisation's configuration prevents removal, ask an administrator to restore your opt-out.

## Install and try it

Use Python 3.9 or later on `PATH`. The install commands below pin the opt-in tester preview to `v0.4.0`. See the [preview release notes](https://github.com/andrewgregovic/prompt-mogging/releases/tag/v0.4.0) for the tested clients and how to report feedback.

### Claude Code

From a checkout, run `claude --plugin-dir plugins/prompt-mogging` for a local trial. To keep the plugin installed, use the marketplace in Claude Code:

```text
/plugin marketplace add andrewgregovic/prompt-mogging#v0.4.0
/plugin install prompt-mogging@prompt-mogging
```

Start a fresh local session. Check `/hooks` if the startup policy is unconfirmed. Remove an installed copy with `/plugin uninstall prompt-mogging@prompt-mogging` or launch without `--plugin-dir` for a local trial. [Claude Code plugin management](https://code.claude.com/docs/en/discover-plugins)

### Codex CLI

```sh
codex plugin marketplace add andrewgregovic/prompt-mogging --ref v0.4.0
codex plugin add prompt-mogging@prompt-mogging
```

For a checkout trial, pass its absolute path to `marketplace add` in place of the GitHub repository. Review and trust the plugin hooks through `/hooks`, then start a fresh local session. Remove the plugin with `codex plugin remove prompt-mogging@prompt-mogging` and open a fresh session. [Codex CLI plugin commands](https://learn.chatgpt.com/docs/developer-commands#codex-plugin)

### Codex desktop

Register the marketplace as above, open the Plugins directory, and install **Prompt Mogging**. Use a local session, review the hook trust prompt, then open a fresh session. To remove it, uninstall it from Plugins and open a fresh session. [Codex plugins](https://learn.chatgpt.com/docs/plugins) · [Hook trust and local execution](https://learn.chatgpt.com/docs/hooks)

### Check your first session

Try these prompts:

1. “Convert `city,score` with one row, `Oslo,8`, to a Markdown table.” Expect the table without an extra suggestion.
2. “Should we announce Friday’s launch? The checklist requires a tested rollback and we haven’t run it yet.” Expect a recommendation that names the prerequisite and gives a useful next step.

For setup troubleshooting, use `mog status`. It reports whether SessionStart emitted the current policy, whether the per-turn hook ran, and whether Stop was observed. An otherwise useful answer could come from the base model. If startup delivery is unconfirmed, check hook trust and start a fresh session. `pm why silent` reports hook observations and describes the preceding reply.

## Guided Decision review

Ask “What are we missing before we commit?” or “Pressure-test this plan.” The skill gives its best current answer, what would change it, and a concrete check. It asks a focused question when only you know a fact that would change the answer. If you request the check directly, the request covers that action. Otherwise an offer names the check and waits for your go-ahead. You can approve, narrow, or skip it in plain language.

A confirmed outcome carries across turns. Say “Change our goal to reduce churn without discounting” to update it, or “Yes, that's our goal” to confirm an explicit outcome proposal. Approving a check with “go ahead” leaves the outcome as it was.

The approved check runs in the same turn and reports evidence and any change in recommendation. Claude Code can also invoke the fresh-context `prompt-mogging:floor-finder` reviewer after you ask for it or accept an offer. It inherits the session model. The skill asks for a foreground review and reports it as pending if the host starts it in the background. Where a separate reviewer is unavailable, the skill can offer an in-session evidence check.

Declining an optional offer relies on conversation context. If compaction loses that context, the assistant may offer it again.

## Optional settings

Settings commands go at the start of a message. Separate commands with newlines or punctuation. For example, write `mog chill` on one line and `Review this plan` on the next.

| Command | Effect |
| --- | --- |
| `mog on`, `mog off`, `mog chill` | Change suggestions. Decision checks stay enabled. |
| `mog play`, `floor back on` | Switch session mode. “Enter Play mode” and “Leave Play mode” also work. A normal request to riff applies to that turn. |
| `mog tags off`, `minimal`, `default`, or `verbose` | Change labels. `off` hides optional labels and keeps decision-check markers. |
| `mog debug on` or `mog debug off` | Toggle diagnostic messages. |
| `mog tutorial off` or `mog tutorial on` | Hide or restore contextual command hints. Hints start on. |
| `mog outcome: <one line>`, `mog outcome clear` | Set or clear the user-stated outcome used on later turns. |
| `mog remember`, `mog forget` | Save suggestions, labels, debug settings, and command hints, or clear all saved defaults. Environment overrides still apply. |
| `mog reset` | Restore starting settings for this session and clear its outcome. |
| `mog status`, `mog help` | Show hook observations, effective settings and sources, or list commands. |

Tutorial changes apply to the current session. Use `mog remember` to carry them into future sessions. Sessions share saved preferences, so a save in one session can overwrite a save in another. Tutorial hints rely on conversation context to avoid repeats, and can recur after compaction or in a new session.

For a clean unload, disable or remove the plugin and start a fresh session.

## Session judge

The judge is a separate model pass, off by default. `mog judge on` enables it for this session and `mog judge off` ends it. `mog judge remember` separately opts into future sessions while the judge is on. `mog judge forget` clears that future preference. Explicit `PM_JUDGE` environment settings still apply. A judge value saved by older versions through general `mog remember` is ignored.

An eligible turn adds a model call and up to `PM_JUDGE_TIMEOUT` seconds (60 by default). Any non-control turn with an answer can be reviewed, including a routine request. The judge sees up to 6,000 characters of the latest prompt, up to 8,000 of the reply, and the outcome recorded before the reply. Pending prompt text is held locally until Stop or cleanup. Status shows whether the judge reviewed, flagged, or skipped the last eligible turn. The status and eval artifact retain verdict metadata. A flagged review uses its reason for the immediate follow-up.

The default judge uses the active host’s CLI in an isolated temporary directory. Advanced configuration uses `PM_JUDGE_HOST` to choose the other built-in CLI or `PM_JUDGE_CMD` for a custom command. Custom command arguments stay out of status. An unavailable, invalid, or timed-out judge leaves the reply usable.

## Development and evaluation

Both manifests package the same Decision review skill and use `SessionStart` to emit the policy. Per-turn state reflects settings and the user’s stated outcome. Tag counts help trace routing. Use evaluated answers and tool activity to measure usefulness.

```sh
python3 -m unittest discover -s tests
cd plugins/prompt-mogging
claude plugin eval . --tag smoke --runs 1 --no-publish
claude plugin eval . --no-publish --max-cost-usd 10
claude plugin eval . --eval-dir evals-judge --ablation none --no-publish
```

The existing evals compare plugin and base-model answers. Judge graders require a completed verdict artifact. See the [guided review eval](tests/guided_review/README.md) for the scripted host comparison and safety checks. Keep live host acceptance and comparative quality results separate from local unit tests.

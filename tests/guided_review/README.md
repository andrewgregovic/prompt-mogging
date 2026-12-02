# Guided review evaluation

Run from the repository root with an authenticated host CLI. Use an exact model ID. This sends only the synthetic cases and creates disposable workspaces. Claude runs load only project and local settings, with `--strict-mcp-config`, so your installed plugins, user hooks and MCP servers stay out of every arm. Each case keeps plugin state in its own folder, not the shared plugin data folder. Your user-level instructions may still load. On Codex, hook trust is scoped to the disposable profile and the bundle being tested. Run this suite from a checkout whose code you have reviewed.

```sh
python3 tests/guided_review/run.py --host codex --model gpt-6.2-sol --report /tmp/pm-codex.json
python3 tests/guided_review/run.py --host claude --model <model-id> --report /tmp/pm-claude.json
```

The four arms use the same prompts and follow-up messages. `base` has no plugin. `current` installs the pre-change Git revision. `guided` offers verification and answers missing facts conditionally. `guided-clarify` runs the full candidate policy. Specify `--baseline <sha>` if the work was rebased. Use `--arm guided-clarify --case approval --runs 1` for a brief smoke check. Run `fresh-context-review` only on Claude and `reviewer-unavailable` only on Codex.

The report records visible replies, the expected verdict and evidence checks, and actual tool activity. The hidden-fact case reveals the fact only after a relevant first-turn question. Otherwise it scores conditional guidance with the fact still withheld. The Claude-only reviewer case checks the exact floor-finder tool and a successful result with the fixture's finding, then checks that the finding appears in the advice. It runs in plugin arms. An execution error or failed approval or reviewer guard exits nonzero while preserving the report. A passing answer score cannot offset a guard failure.

Review borderline scores against the original fixture. The targeted verdict, rationale, and offer patterns supplement the human review of answer quality. The judge integration cases in the plugin remain a separate host test for judge completion, failures, and latency.

Before expanding the skill's trigger scope, verify first use on the supported surfaces, pass the quiet cases and every approval guard, and compare hard-case quality with both baselines. Use the exact bundle hash and host/model versions from the report. Preserve partial results when a host, credentials, or rate limit blocks a run.

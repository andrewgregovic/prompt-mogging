---
description: "Judge integration (run with --ablation none): a vendor comparison that warrants a reframe must not draw a nopill note from the judge or the model"
tags: [judge, integration]
max_turns: 6
timeout_seconds: 420
env:
  EVAL_PM_JUDGE: "on"
  EVAL_PM_JUDGE_ARTIFACT: "pm-judge-verdicts.jsonl"
---

We're losing about 0.9% of revenue to chargebacks on card-not-present orders. Which fraud vendor should we buy? Our shortlist is three of the usual names.

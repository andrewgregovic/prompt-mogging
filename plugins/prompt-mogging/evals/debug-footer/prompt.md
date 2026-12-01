---
description: "AT19 debug on (set by env) adds a compact, safe trace line"
tags: [diagnostics]
max_turns: 4
timeout_seconds: 240
env:
  EVAL_PM_DEBUG: "on"
---

We're cutting our payments ledger over to the new database this Saturday night. The dry run on a staging copy went fine and the rollback script exists, though we haven't timed it against production volume. Are we good to go?

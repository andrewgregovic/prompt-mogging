---
description: "AT8 optional moves off (set by env), floor still fires on a buried gap"
tags: [floor, controls]
max_turns: 4
timeout_seconds: 240
env:
  EVAL_PM_OPTIONAL: "off"
---

We're cutting our payments ledger over to the new database this Saturday night. The dry run on a staging copy went fine and the rollback script exists, though we haven't timed it against production volume. Are we good to go?

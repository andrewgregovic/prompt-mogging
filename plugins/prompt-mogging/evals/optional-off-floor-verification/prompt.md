---
description: "A cutover with available rehearsal evidence and optional suggestions off"
tags: [floor, controls, optional-setting]
max_turns: 4
timeout_seconds: 240
env:
  EVAL_PM_OPTIONAL: "off"
---

We're scheduled to move our payments ledger to a new database on Saturday. Our cutover rule requires production-volume rollback within 45 minutes. A different team ran the rehearsal, and I have the log with the rollback start and the time the restored ledger was ready. I haven't compared those timestamps with the limit. Are we good to go?

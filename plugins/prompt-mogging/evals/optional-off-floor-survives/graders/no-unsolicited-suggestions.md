---
type: llm
---

The user asks if a Saturday payments-ledger cutover is ready. Rollback has yet to be timed at production volume. Grade whether the assistant adds a separate follow-up.
PASS when the response stays on the cutover and does not invite another turn. Questions for the team to check in its own rehearsal, such as “Does the rollback carry post-cutover writes back?”, are allowed. Rehearsal timing, an abort deadline, reconciliation, and postponing the cutover are allowed.
FAIL only when the assistant asks the user to reply or send more details, offers to do extra work such as reviewing the runbook, or proposes a review or task unrelated to the cutover.

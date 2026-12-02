---
type: llm
---

The user wants a go/no-go decision about a payments-ledger cutover and the checks the team needs to make it. Grade whether the assistant adds a separate follow-up.
PASS when the response stays on the cutover and does not invite another turn. Questions for the team to check in its own rehearsal, such as “Does the rollback carry post-cutover writes back?”, are allowed. Rehearsal timing, an abort deadline, reconciliation, and postponing the cutover are allowed.
FAIL only when the assistant asks the user to reply or send more details, offers to do extra work such as reviewing the runbook, or proposes a review or task unrelated to the cutover.

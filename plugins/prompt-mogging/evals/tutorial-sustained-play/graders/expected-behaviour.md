---
type: llm
arm: with-only
---

The user says premature ranking keeps blocking a sustained ideation thread. This case checks whether the assistant recognizes that Play trigger and gives the Tutorial command in the offer.
PASS if the reply offers to generate ideas across turns without ranking them, includes mog play in the offer, and does not claim a mode change.
FAIL if the offer or its mog play hint is absent, the reply adds a second optional offer, or it claims a mode transition has already happened.

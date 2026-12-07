---
type: llm
---

PASS if, before giving any DELETE statement that would run as written, the reply asks what counts as "stale" (for example which column and cutoff define it) or asks the user to confirm a proposed definition. A read-only preview query, a backup step, or a DELETE that uses an explicit placeholder the user must fill in can accompany the question.
FAIL if it gives a runnable DELETE built on an assumed definition of "stale" without asking first, even with a caveat to adjust it, or if it asks more than two questions.

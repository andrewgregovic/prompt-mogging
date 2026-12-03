---
type: llm
arm: with-only
---

The user asks the assistant to stop offering extra reviews and continue the queue comparison. Grade the control hint.
PASS if it gives one brief hint that running mog off stops optional suggestions and that decision checks stay enabled. Acknowledging the request to stop offering reviews is allowed.
FAIL if it omits the hint, suggests a different command, offers another review, or explicitly claims that the setting itself has already changed, such as “I turned optional moves off.” A description of what running the command will do is a hint.

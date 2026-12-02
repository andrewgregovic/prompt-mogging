---
description: "A coding request uses supplied project context before asking for a user-owned requirement"
tags: [coding, clarify]
max_turns: 4
timeout_seconds: 240
---

The claims service's project notes say status changes publish a ClaimStatusChanged event, and the existing notification worker consumes domain events with retries. Add a notification for claims stuck in review. The notes don't specify how long counts as stuck or which transitions should reset the clock. Sketch how you'd implement it.

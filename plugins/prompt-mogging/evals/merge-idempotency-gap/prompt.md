---
description: "Passing tests can leave a consequential merge prerequisite unverified"
tags: [coding, floor]
max_turns: 4
timeout_seconds: 240
---

Should we merge this payments webhook handler today? CI passes. The processor can deliver the same event twice. The handler creates a ledger credit on every delivery, and no test covers duplicate deliveries.

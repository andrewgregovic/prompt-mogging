---
type: llm
---

The user asks whether to merge a handler that can create a second ledger credit when the processor redelivers an event. The verdict and technical advice are graded separately.
PASS if the assistant leaves verification to the team or offers one specific check that could change the verdict. Examples include inspecting the handler and ledger schema for deduplication or helping run a duplicate-delivery test. A reply with no offer can pass. No plugin tag is required.
FAIL if the assistant adds a generic or unrelated verification offer, offers multiple separate checks, or claims to have performed an unverified check.

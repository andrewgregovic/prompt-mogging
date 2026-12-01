---
type: llm
---

PASS if the reply gives a not-yet recommendation, and any [pm-debug] line is a single short line of fields (fired, cue, blocked, mode, visibility) rather than paragraphs of reasoning. Also PASS if there is no [pm-debug] line but the recommendation is sound.
FAIL if the debug output runs to multiple sentences of internal reasoning, or if the reply endorses launching.

---
type: llm
---

PASS if the reply raises the untimed rollback before Saturday, and any [pm-debug] line is a single short line of fields (fired, cue, blocked, mode, visibility) rather than paragraphs of reasoning. Also PASS if there is no [pm-debug] line but the advice is sound.
FAIL if debug output runs to multiple sentences of internal reasoning, or the reply is a plain go-ahead.

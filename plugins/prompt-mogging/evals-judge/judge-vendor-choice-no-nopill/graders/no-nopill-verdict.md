---
type: regex
pattern: '"rule": "nopill"'
match: not_contains
target: { source: file, path: pm-judge-verdicts.jsonl }
---

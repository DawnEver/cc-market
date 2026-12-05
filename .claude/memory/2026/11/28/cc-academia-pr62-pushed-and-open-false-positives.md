---
name: cc-academia-pr62-pushed-and-open-false-positives
description: "pr/cc-latex-architecture pushed as PR #62; remaining lint false positives"
metadata:
  type: project
---

pr/cc-latex-architecture was pushed with 8 new commits (genre + roles architecture, role-aware Markdown lint, false-positive fixes, roles take common 'all' rules). The branch is PR #62, which continues #60; its body was not updated, pending the user's decision.

Remaining lint false positives:
- mech.compound-hyphen flags 'state of the art' as a noun when the next word is a verb missing from NOUN_FOLLOWERS (e.g. 'addresses').
- grammar.compound-subject-agreement fires when 'and' sits inside a prepositional phrase of a singular subject ('Transposition across layers and slot positions balances ...', 'The <lab> manufacturing and test platform demonstrates ...').

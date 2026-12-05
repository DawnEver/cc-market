---
name: contrast-join-yet-and-hyphen-false-positive
description: "sentence.no-contrast-join now catches ', yet' (214e792); mech.compound-hyphen misfires on noun use"
metadata:
  type: project
---

Commit 214e792 on pr/cc-latex-architecture adds ", yet" to the sentence.no-contrast-join vocabulary pattern and rule statement, with tests (", yet" flagged, "not yet" clean). Found while linting an IEMDC tutorial abstract: ", yet" passed lint although the rule bans it.

Known false positive, not yet fixed: mech.compound-hyphen asks to hyphenate "the state of the art" and "high voltage" even when used as nouns; hyphenation should apply only before a noun (state-of-the-art machine, high-voltage insulation).

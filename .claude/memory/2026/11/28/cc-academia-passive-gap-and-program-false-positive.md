---
name: cc-academia-passive-gap-and-program-false-positive
description: "cc-academia 2.0: no passive-voice rule; program->programme lint misfires on computer programs"
metadata:
  type: project
---

Found while linting an IEMDC tutorial proposal with cc-academia 2.0 (branch pr/cc-latex-architecture):

- Rule gap: the knowledge base has no rule or lint on agentless passive voice (no "passive" anywhere in rules.tsv or vocabulary). Runs like "X is reviewed. Y is verified. Z is exported." pass lint; sentence.concrete-actor-action only covers nominalised subjects. Proposed (pending user approval): rule sentence.agentless-passive plus a lint flagging two or more "is/are/was/were + past participle" sentences without "by" in one paragraph.
- False positive: mech.spelling-variant (british) flags "programs -> programmes" even for computer programs (e.g. "CNC bending programs"); the rule itself says non-computer only, but the lint cannot tell.
- Known since 2026-11-28 (see contrast-join-yet-and-hyphen-false-positive): mech.compound-hyphen misfires on noun use; also opener-run and short-run checks join lines across headings or list sections, and mech.unit-spacing asks for LaTeX thin spaces in markdown input.

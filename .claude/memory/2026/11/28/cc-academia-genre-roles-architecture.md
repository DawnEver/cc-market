---
name: cc-academia-genre-roles-architecture
description: "cc-academia genre + roles architecture merged into pr/cc-latex-architecture; follow-ups"
metadata:
  type: project
---

cc-academia now has a genre source axis: knowledge/genres/{paper,proposal,tutorial-proposal,funding-proposal}/ with genre.toml (one-level extends; [roles] maps section headings to roles). Roles summary, objectives, plan, bio, impact are scope tokens; a project picks its genre with a 'genre' row in .academia/profile.tsv (or --genre). Roles are running text and take common 'all' rules (fix c5277e4). lint-prose reads .md role-aware (headings -> roles via Config.roles), skips images/tables, treats list items as units; false positives fixed: noun 'state of the art', CNC 'programs', md thin-space, 'How X' in plan, verb-coordination compound subject, kW/kg.

Merged into pr/cc-latex-architecture (task branches pr/genre-core/-content/-lint and their worktrees removed); 9 commits ahead of origin, unpushed, no PR yet.

Follow-ups: move about 8 paper-only common rules (introduction.roadmap, conclusion.tense, self-reference, abstract.finding-then-value, ...) into genres/paper; split venues/iemdc-2027 by genre; per-role word-limit dimension; unknown-genre error names a nonexistent 'genre-authoring' workflow; compound-subject false positive on 'The X manufacturing and test platform demonstrates'.

# Markdown manuscripts

`lint-prose`, `lint-table`, `check-data` and `word-count` read a `.md` file as well as LaTeX: name it
(`academia-write lint-prose scratch/introduction.md`, `academia-write word-count scratch/introduction.md`).

- `#` headings are the sections; `## Introduction`, `## Abstract` set the part.
- IEEE numeric citations (`[3]`, `[5]–[9]`) read as citations; the `References`/`Bibliography` section is not prose.
- Image alt text is the caption; `[^id]` is a footnote; `$$` blocks are display maths; pipe tables are tables.

A check Markdown cannot express is printed as `skipped for Markdown: <rule> (<reason>)`; `compile` and
`page-budget` need the LaTeX build.

---
name: docx
description: Word <-> Markdown round trip with tracked changes - transcribe a .docx (form, proposal, report) to anchored Markdown, iterate on the Markdown, render it back into the original template as Word revisions (w:del for the old text, w:ins for the new, by the user's name), build a structured document, diff two documents as tracked changes, convert to PDF on demand. Use for "fill this Word form", "edit the docx", "update the proposal in Word", "render with track changes", "compare these two versions" (including the same requests in Chinese).
argument-hint: <command> [docx-file] [md-file]
---

# docx — Word <-> Markdown round trip

Markdown is the **working copy** (iteration, comparison, `git diff`); `.docx` is the **delivery**; PDF is
**on demand only**. Run `academia docx` as `uv run --project "<plugin-root>" academia docx ...` (see
`skills/_shared/running-the-cli.md`; `<plugin-root>` comes from this skill's path). It needs the `docx`
extra: `uv sync --project "<plugin-root>" --extra docx`. What each command promises:
`reference/contract.md`.

## Where tasks live

`<task-root>` = `<data-root>/cc-docx/workspace/ongoing/`; `<data-root>` is `ACADEMIA_DATA_ROOT`, else the
nearest research tree above the working directory (`academia doctor` prints it). One directory per task,
`<yyMMdd>-<slug>/`: templates in `src/`, the authoritative Markdown and `project.toml` (source template
paths, `iteration`, delivered `outputs`) at its root, rendered files in its own `out/`. Bump `iteration`
on every substantive revision. Finished tasks move intact to `<data-root>/cc-docx/workspace/archived/<yyMMdd>/<slug>/`.

## Workflow map

| Phase | File | Command | What happens |
|-------|------|---------|--------------|
| Extract | `01-extract.md` | `academia docx extract <in.docx> [out.md]` | Transcribe to Markdown; stamps invisible `ccxN` bookmarks into the docx so content can be patched back |
| Edit | `02-edit.md` | edit the `.md` | AI and human iterate on Markdown; anchors (`<!-- ccxN -->`) are the map |
| Render | `03-render.md` | `academia docx render <in.md> <template.docx> [out.docx] [--author NAME] [--revision-granularity word|block] [--block-section TITLE]... [--no-track-changes]` | Patch the Markdown back into the anchored template, styles preserved, changes as revisions |
| PDF | `04-pdf.md` | `academia docx pdf <in.docx> [out.pdf]` | Word conversion (Windows) — only when a PDF is needed |
| Build | `reference/contract.md` | `academia docx build <content.toml> <out_dir> [--baseline <docx>] [--name <stem>]` | Structured content data file (TOML) -> clean Word document; with `--baseline` also a colour-coded review |
| Words | `reference/job-advert.md` | `academia docx words <in.md> [--limit N]` | Visible word count of the Markdown; refuses over the limit (jobs.ac.uk adverts: under 500) |
| Diff | `reference/contract.md` | `academia docx compare <original.docx> <revised.docx> <out.docx>` | Tracked-changes diff via Word's Compare engine (Windows) |

Read the phase file for the step you are at and follow it. Document categories with their own rules:
`reference/job-advert.md` (PhD studentship and job adverts).

## Hard rules

1. **Markdown is authoritative** for content; the template docx is read-only input for renders.
2. `<!-- ccxN -->` comments and the matching `ccxN` bookmarks are the round-trip map — never delete or reorder them.
3. To fill a blank answer slot, write the text on the same line as its anchor (`<!-- ccx7 --> My answer`). An anchor line alone keeps the block empty.
4. New content (no anchor) is inserted after the previous anchored block, where you wrote it.
5. Verify every render: re-extract the output and diff against the input Markdown.
6. **Honesty over padding.** Answer exactly what the question asks; state only facts from the source material. When information is missing, say so, mark the gap with `==(...)==` highlight and wait for the user — never invent, never pad to a word count.
7. PDF last, never first. The default deliverable is the Word file.
8. **Review mode is the default.** Rendered changes stay accept/reject revisions; use `--no-track-changes` only when the user explicitly asks for a clean copy.
9. **The user approves the Markdown before any render.** Extract and edit, then show the user the
   edited Markdown (or its diff against the transcript) and stop. Render only after the user approves
   that version; an edit after approval needs approval again. Nothing rendered is copied to the user's
   own folders until the user has seen it.
10. **Prose written or rewritten here follows the cc-academia language rules.** The task root carries
   `.academia/profile.tsv` naming the genre (`genre <id>`, when one exists) and the author's preset
   (`preset <id>`); before showing the Markdown, run
   `academia write lint-prose <file.md>` and judge the reviewer rules it cannot check (`wording.plain`:
   everyday words, no ornate ones such as "impetus" or "underpin"). Hits inside fixed template text are
   reported, not rewritten.

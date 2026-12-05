---
name: slides
description: Template-faithful PowerPoint decks - reuse slides of the user's own template as patterns, pour figures, text and tables into their slots from a deck.toml spec, build a new .pptx, lint it and render it with Microsoft PowerPoint to look at the result. Also rewords an existing deck through anchored Markdown. PDF only on demand. Use for "make slides from these figures", "build a deck in my template", "reword this presentation" (including the same requests in Chinese).
argument-hint: <task or deck> [template.pptx] [figures dir]
---

# slides — template-faithful decks

The spec (`deck.toml`) is the **working copy**; the user's template `.pptx` is read-only input; the built
`.pptx` is the **delivery**; the rendered preview is how you **see** it. Run `academia slides` as
`uv run --project "<plugin-root>" academia slides ...` (see `skills/_shared/running-the-cli.md`;
`<plugin-root>` comes from this skill's path). It needs the `slides` extra:
`uv sync --project "<plugin-root>" --extra slides`. Preview and PDF also need Microsoft PowerPoint and
Ghostscript (on Windows, preview works without Ghostscript); equations need Office's
`MML2OMML.XSL` (or `ACADEMIA_MML2OMML`). What each command promises, and the PowerPoint renderer notes: `reference/contract.md`.

## Where tasks live

`<task-root>` = `<data-root>/cc-slides/workspace/ongoing/`; `<data-root>` is `ACADEMIA_DATA_ROOT`, else the
nearest research tree above the working directory (`academia doctor` prints it). One directory per task,
`<yyMMdd>-<slug>/` with `deck.toml`, `project.toml` (template, `iteration`, `outputs`), `src/` (template
copies), `figures/` (inputs), `out/` (built decks, `out/preview/`). Bump `iteration` on each substantive
rebuild and append delivered files to `outputs`. Finished tasks move intact to
`<data-root>/cc-slides/workspace/archived/<yyMMdd>/<slug>/`.

## Workflow map

For scientific or engineering comparison decks, read `reference/analysis-presentations.md` when
planning the narrative, selecting plots, or reviewing evidence and readability.

| Phase | File | Command | What happens |
|-------|------|---------|--------------|
| Inspect | `01-inspect.md` | `academia slides inspect <template> [--slides N]` | Find the pattern slide(s); read their slot labels |
| Spec | `02-spec.md` | write `deck.toml` | Map inputs -> patterns and slots; `keep` template slides |
| Build | `03-build.md` | `academia slides build <deck.toml>` | New dated deck in the task's `out/` |
| Restyle | `reference/contract.md` | `academia slides restyle <deck> --pattern-slide <n> --slides a,b -o <out>` | Existing deck's tables take the deck's own style |
| Verify | `04-verify.md` | `academia slides lint`, then `academia slides preview`; read `contact.png` | Mandatory after every build |
| Reword | `05-reword.md` | `academia slides extract` -> edit -> `academia slides reword` | Text-only edits of an existing deck |
| PDF | `06-pdf.md` | `academia slides pdf <deck>` | Only when a PDF is actually needed |

Read the phase file for the step you are at and follow it.

## Hard rules

1. Never modify the template or the user's original files; copy them into the task's `src/` / `figures/`. Builds write new files only.
2. Every build -> `lint` -> `preview` -> **read `contact.png`** (then single slides if anything looks off) before telling the user it is done. Report remaining warnings plainly.
3. Keep image aspect (`contain` default, `cover` if the user wants boxes filled). `stretch` only on request.
4. No invented wording: titles and captions come from the inputs or the user. If a name is a guess, say so and ask.
5. The first preview in a session opens PowerPoint in the background — say so once.
6. PDF last, never first.
7. Content rulings (`reference/contract.md`): formulas are native equations (`$...$`), never plain
   text; explanations go phenomenon -> cause -> conclusion; no filler captions under figures; tables
   take the deck's own table style.

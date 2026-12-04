# academia-slides — the contract

What each command promises, and how PowerPoint is driven.

## The contract (what the scripts promise)

### `academia-slides inspect <deck.pptx> [--slides 3,19] [--json]`

- Lists slide size, layouts, and every shape: kind, geometry (inches), text, and **slot label**.
- Slot labels are the fill order `academia-slides build` uses: `title`, `image[i]`, `text[i]`,
  `table[i]`, numbered in **reading order** (rows top→bottom — a shape joins a row when its top is
  within half a height of the row's first shape — then left→right). Shapes are listed in z-order.
- Kinds: `title`, `footer` (slide number / date / footer placeholders), `picture`, `table`,
  `text` (non-empty text frame), `static` (everything else, incl. groups and empty boxes).

### `academia-slides build <deck.toml> [output.pptx]`

- Opens the template read-only; writes a **new** file (default
  `<spec dir>/out/<template-stem>-<yyMMdd>.pptx`). Refuses to write over the template.
- Per `[[slides]]` entry:
  - `keep = N` → template slide N, unchanged, at this position.
  - `pattern = "name"` → a new slide on the pattern slide's layout. Every pattern shape is
    re-created in z-order: slots are filled from `title` / `images` / `texts` / `tables`;
    `static` and `footer` shapes are copied verbatim with their relationships (images, links,
    charts, SmartArt). Hyperlinks to *other slides* are removed — the target may be dropped, and
    keeping the link would smuggle that slide back into the package.
- Images: `contain` (default; aspect kept, centred in the slot box), `cover` (fills the box,
  symmetric crop), `stretch` (explicit opt-in to distortion). `""` leaves a slot empty.
- Text: replaces the slot's paragraphs keeping the first paragraph's paragraph/run formatting;
  two leading spaces per indent level; `**bold**`; `\n` separates paragraphs.
- Equations: `$LaTeX$` inline, a whole paragraph `$$LaTeX$$` displayed, `\$` a literal dollar.
  Each becomes a native, editable PowerPoint equation (OMML in `a14:m`, slot size, Cambria Math):
  LaTeX → MathML (`latex2mathml`) → OMML (Office's `MML2OMML.XSL`, or `$ACADEMIA_SLIDES_MML2OMML`).
  The fallback run keeps `$LaTeX$`, so `extract` round-trips it. An unbalanced `$`, `$$` sharing
  a paragraph, unparsable LaTeX or a missing XSL → hard error, never plain text.
- Tables: row count follows the spec (extra rows copy the last row), columns are fixed. A
  pattern's `table_style = N` gives its tables the style of the first table on template slide N
  (tblPr + style id; per cell role — header row / first column / body — tcPr, alignment, size,
  run fill); text, bold and equations are kept.
- `add_texts` / `add_images` / `add_tables` on a `keep` or `pattern` slide add boxes at explicit
  positions (inches); the full spec is the docstring of `src/academia/documents/slides/build.py`.
- **Unfilled slots are dropped** — template content never leaks into generated slides.
- More items than slots, unknown pattern, missing file, out-of-range slide → hard error.
- Template slides not listed with `keep` (including pattern slides) are removed.
- Shape ids are renumbered per slide (unique); connector end-points follow their shapes.

### `academia-slides lint <deck.pptx> [--strict]`

- Errors (exit 1): `distorted-image` (>1 % from source pixel aspect after crop), `off-slide`.
- Warnings (exit 1 only with `--strict`): `overlap` (>2 % of the smaller box), `empty-placeholder`,
  `text-overflow` (character-count estimate; skipped when the box has shrink-on-overflow).
- A floor, not a verdict. Overlap inherited from the user's own pattern is legitimate — report it,
  don't "fix" the user's layout unasked.

### `academia-slides preview <deck.pptx> [out_dir] [--dpi 80] [--columns 3]`

- Microsoft PowerPoint exports a PDF (`documents/slides/powerpoint.py`), Ghostscript rasterises it to
  `slide-NN.png`, and `contact.png` tiles all slides. Windows without Ghostscript: PowerPoint
  exports each `slide-NN.png` itself (COM, read-only, `WithWindow=False` — never the user's focus). Default out_dir
  `<deck dir>/preview/<deck stem>/`. Read `contact.png` first.

### `academia-slides restyle <deck.pptx> --pattern-slide N --slides 23,24 -o <out.pptx>`

- Same restyle for an existing deck: every table on `--slides` takes the style of the first table
  on slide N. Writes a new file (refuses the input path); nothing else changes.

### `academia-slides pdf <deck.pptx> [output.pdf]` — on demand only

### `academia-slides extract <deck.pptx> [out.md]` / `academia-slides reword <deck.md> <source.pptx> [out.pptx]`

- Wording loop for an existing deck. Every text shape / table / notes becomes a block headed by
  `<!-- s<slide_id>/<shape_id> -->` (the round-trip map — never edit or reorder anchors).
- Inside blocks: `<br>` = line break within a paragraph; in table cells `<p>` = paragraph break;
  a content line that looks like structure (`## Slide`, `<!--`, `\`) is escaped with a leading `\`.
- `reword` patches text back by anchor, preserving geometry and first-run formatting; tables
  may change row count. Unknown anchor → error; text outside anchors → ignored with a warning.
- Verify: `extract` of the output equals the edited md (except the source-name header line).

## Renderer notes (PowerPoint)

- **macOS sandbox.** PowerPoint cannot read `/tmp` or arbitrary paths ("PowerPoint can't read …"
  dialog), and scripted `open` fails with `-9074`. `documents/slides/powerpoint.py` stages each deck in
  `~/Library/Containers/com.microsoft.Powerpoint/Data/tmp/academia-slides/<token>/` under a unique file
  name, opens it with `open -g -a`, saves as PDF through an HFS path, copies back, closes, and
  deletes the staging dir. Don't bypass this.
- AppleScript `save as PNG` silently writes nothing — hence PDF + Ghostscript.
- PowerPoint AppleScript has no `whose` filtering (`-1750`); iterate presentations by index.
- Windows: COM via pywin32 (`SaveAs(pdf, 32)`). Other OSes: LibreOffice fallback (lower fidelity).
- Previewing opens and closes the deck in PowerPoint in the background; tell the user before the
  first preview of a session.


## Content rules (user rulings 2026-11-23)

1. **Equations are equations.** Every formula on a slide is a native equation (`$...$`), never
   plain text such as `k = (P_DC + P_AC)/P_DC` or Unicode pseudo-subscripts.
2. **Phenomenon first, then cause.** An explanation slide (or sequence) shows what is observed
   (figure, table, numbers) first, then the mechanism (equations), then the conclusion.
3. **No filler under figures.** No caption that repeats the title or names the view ("contour
   view"); text under a figure must add information.
4. **Tables use the deck's own table style** — `table_style = N` on a pattern, or
   `academia-slides restyle` for an existing deck — never a generic style such as python-pptx's default.

## Known limits

Leading spaces in text are read as indent levels (two per level). Fields (slide number, date)
inside a *text slot* become plain text once filled. Text inside group shapes and charts are not slots (copied as static; a copied chart shares its
data part with the template's chart). `text-overflow` is an estimate — the preview is the truth.

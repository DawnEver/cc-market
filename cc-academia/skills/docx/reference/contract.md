# academia docx — the contract

What each command promises. Read before changing a render or debugging one.

## The contract (what the scripts promise)

### `academia docx extract <input.docx> [output.md]`

- Transcribes **all** body content in document order: paragraphs, lists, tables, section breaks. Headers/footers are captured as blockquotes at the top.
- Writes an invisible bookmark pair (`ccx1`, `ccx2`, …) around **every** body block in the input docx (paragraphs, tables) so the render pass can find them again. Bookmarks are invisible in Word (View ▸ Bookmarks is off by default).
- Emits `<!-- ccxN -->` on its own line before each block in the md — these are the round-trip map. **Do not delete or reorder them.**
- Tables: merged cells are expanded into an *effective matrix* (content repeated in spanned positions) so md and docx map 1:1 positionally. Rendered as plain `|` Markdown tables.
- Inline formatting: `**bold**`, `*italic*`, `` `code` ``, `[text](url)`, `==highlight==` (yellow highlight in Word; `==**text**==` combines highlight + bold), `$...$` an inline equation and a whole-paragraph `$$...$$` a display equation (native Word equations through Office's MML2OMML.XSL, or `$ACADEMIA_MML2OMML`; equations already in the document are kept but not transcribed). Both directions round-trip; the grammar is `documents/markdown.py`, shared with the manuscript checks. `w:ins` (track-changes) runs are read back as plain text — the revision layer lives only in the docx.
- **Idempotent**: running twice on the same docx is safe (existing `ccx*` bookmarks are skipped, blocks already anchored keep their ids; new blocks get new ids).
- Never modifies the input docx except adding bookmarks. If you need a pristine original, keep a copy.

### `academia docx render <input.md> <template.docx> [output.docx] [--author NAME] [--revision-granularity word|block] [--block-section TITLE]... [--no-track-changes]`

- Reads the **original** template (must still contain the `ccx*` bookmarks — use the copy that `extract` anchored, or the workflow breaks).
- Walks md blocks in order; for each anchored block it replaces the docx block's content:
  - paragraph → runs replaced (inline md parsed), paragraph style preserved
  - table → row count synced (extra rows appended by deep-copying the last row's XML; excess dropped), then every effective cell filled from the md
  - unanchored block → inserted **after the previous anchored block** (same document position where you wrote it in the md)
- Images: an unanchored line made only of `![caption](path)` tokens inserts one centred picture paragraph; several images on one line share the text width side by side. Paths are relative to the md file; a missing file is an error. `extract` does not transcribe pictures back, so re-extracting drops these lines — keep them in the md.
- Headings: anchored headings keep their original Word style; new unanchored headings map md `#`-level → Heading 1–6.
- Markdown escapes: `extract` backslash-escapes the characters render reads as markup (`\`, `*`, `|`, `` ` ``, `$`, `==`, `_` at a word boundary, a `[` that would open a link); render decodes every backslash escape before ASCII punctuation (`\_`, `\#`, ...) back to the literal character, so extract → render of an unchanged transcript yields no revisions.
- Run-boundary spaces are preserved via `xml:space="preserve"` (without it Word silently drops spaces between runs — "adding ==GBP 200,000== by" renders as "addingGBP 200,000by").
- **Review mode is the default for every project:** a changed paragraph is diffed word by word (`--revision-granularity word`, the default): unchanged words keep their original runs, removed words become deletions (`w:del`, `w:delText`) in their original formatting (bold, superscript, a whole field such as a citation when its text changed), added words become insertions (`w:ins`) formatted like the neighbouring run, with bold/italic/highlight/code taken from the Markdown; accepting every revision gives the new text, rejecting every revision the old. `--revision-granularity block` instead makes a changed paragraph one deletion of the whole old text beside one insertion of the whole new text. `--block-section TITLE` (repeatable, default none) applies block granularity only inside the named sections: a section starts at a heading, or a paragraph, whose text matches TITLE case-insensitively (a trailing colon ignored) and ends at the next heading; use it for reference lists, whose renumbered entries are unreadable word by word. Within a word-level diff, a hunk that differs only in whitespace (double vs single spaces, a space added or removed) keeps the original runs and is no revision. Inserted paragraphs (paragraph mark `w:ins`), table rows added (`w:trPr/w:ins`) or dropped (`w:trPr/w:del`, kept until accepted) and extra cell paragraphs (runs and marks deleted) are revisions too. Every revision carries the author (`--author`, default `git config user.name`; with neither, render refuses and says so) and the render time in UTC; revision ids are unique in the document. Blocks whose md content equals the template's current text are left untouched — no revision, and the template's own formatting (e.g. design highlights) survives. A block removed from the md, or emptied, is deleted with its paragraph mark (a removed table: its rows), so accepting removes it. A new paragraph inherits the paragraph properties (style, numbering, indentation) of the block before it. Unchanged detection collapses whitespace (double spaces, NBSP) but compares every other character exactly (curly vs straight quotes are an edit), and compares whole cells (template cells may split one sentence across paragraphs); a block is still treated as changed if the md adds bold (`**`) the template text doesn't carry (e.g. answer marks "Yes / **No**"), or if its highlighted text differs from the template's (a template highlight the md removes, even on one letter, is a change). Consequence: re-extracting such a doc may surface template-intrinsic formatting (highlight marks, NBSP) that the md doesn't carry — expected, not a bug. Use `--no-track-changes` only when the user explicitly requests a clean copy.
- Writes a **new** output file. Never writes over the template. Default output name is `<md-project>/out/<stem>-<yyMMdd>.docx`, beside the authoritative Markdown project's other files; pass an explicit output path to override.

### `academia docx pdf <input.docx> [output.pdf]`

- `documents/office_pdf.py`, the ladder shared with slides: Windows Word COM in a private invisible
  process (`FileFormat=17`, wdFormatPDF); macOS Word via AppleScript, staged in Word's sandbox
  container; elsewhere LibreOffice `soffice --headless`.
- On-demand only — do not run in the daily edit loop. Do not convert while the file is open in Word (COM lock failure).


### `academia docx build <content.toml> <out_dir> [--baseline <docx>] [--name <stem>] [--label <text>] [--kept-above R] [--edited-above R]`

- Reads a TOML data file (never executed) and writes `<name>.docx`, a clean document with a four-level
  bullet hierarchy (• – ▪ ·). The file is validated; a defect names the item and key.

  ```toml
  title = "Document title"
  kept_headings = ["Personnel"]   # optional: headings the review never flags
  [[items]]
  kind = "l1"                     # l1|l2|l3|l4|p take `text`
  text = "Heading"
  [[items]]
  kind = "table"                  # table takes `rows` (first row bold)
  rows = [["A", "B"], ["1", "2"]]
  ```
- With `--baseline`, also writes `<name>_review.docx`: each item shaded by fuzzy match against the
  baseline -- similarity above `--kept-above` (default 0.82) is kept, above `--edited-above` (default
  0.45) edited, else new. This is a colour-coded review, not Word revisions.

### `academia docx compare <original.docx> <revised.docx> <output.docx>`

- Word's own Compare engine (Windows, Word COM): a real tracked-changes document with `w:ins` / `w:del`
  and move markers, attributed to the Word user. Formatting changes are not compared.

### `academia docx words <input.md> [--limit N]`

- Counts the words a reader of the rendered document sees: HTML comments (anchors), heading and list
  markers, table rules, inline markup and link URLs excluded; a link counts by its label, table cells
  by their text. One definition: `core.text.word_count`. Needs no extra.
- With `--limit N`, a count above N exits 2 (usage) naming the excess; otherwise prints the count.


## Common failure modes

- **"anchor not found"**: template was re-exported/re-downloaded after anchoring. Re-run `extract` on the fresh template (or copy bookmarks by editing the same file).
- **Run-level formatting lost on replaced paragraphs**: patch-back replaces runs; character-level formatting from the original paragraph (e.g. a bold label word inside an answer slot) is not preserved — put emphasis in the md instead.
- **Word open on the file** → `pdf` fails with a COM error; close Word first.

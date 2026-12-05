# Phase 3 — Render: markdown → docx (the daily delivery)

```bash
academia docx render <input.md> <template.docx> [output.docx] [--author NAME] [--revision-granularity word|block] [--block-section TITLE]... [--no-track-changes]
```

Default output: `<md-project>/out/<template-stem>-<yyMMdd>.docx`. The renderer rejects an output path that resolves to the template itself.

Review mode is the default for every project: only the changed words become tracked deletions and insertions (`--revision-granularity block` rewrites a changed paragraph whole), both by the author (`--author NAME`, default `git config user.name`) at the render time, and Word tracking is enabled. Use `--no-track-changes` only when the user explicitly requests a clean copy with changes already accepted.

## What happens

- The template must be the same file that `academia docx extract` anchored (it carries the `ccxN` bookmarks). Unknown anchors or paragraph/table kind mismatches fail before rendering; re-run Phase 1 on a fresh template when its anchors changed.
- Walks the md in order:
  - anchored paragraph → its runs are replaced with the parsed inline markdown, paragraph style preserved
  - anchored table → row count synced (rows appended by deep-copying the last row; excess dropped), then every grid cell filled from the md
  - unanchored block → inserted after the previous anchored block (heading level maps to Heading 1–6; tables get Table Grid style)
  - header/footer blockquotes → the anchored header/footer paragraph is replaced
- Anchors present in docx but absent from md are left untouched. Anchors referenced by md but absent from docx are errors.

## Verify (mandatory)

```bash
academia docx extract <task-root>/<project>/out/X-<yyMMdd>.docx /tmp/x-re.md
diff <(sed '1d; s/ *$//' <task-root>/<project>/x.md) <(sed '1d; s/ *$//; s/<!-- ccx[0-9]* --> //' /tmp/x-re.md)
```

Expected diffs only: the transcript filename line, trailing whitespace, and `ccxN` anchors gained by previously-unanchored content. Anything else = bug, investigate before delivering.

## Then

Open the rendered docx in Word (or convert to PDF, Phase 4) and confirm layout is intact before sending it out.

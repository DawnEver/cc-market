# 05 — Reword an existing deck

For text-only changes to a deck that already exists (no layout changes):

```bash
academia-slides extract <task>/src/Deck.pptx <task>/deck.md
# edit wording in deck.md — keep every <!-- s<slide>/<shape> --> anchor line as is
academia-slides reword <task>/deck.md <task>/src/Deck.pptx      # → <task>/out/Deck-<yyMMdd>.pptx
academia-slides extract <task>/out/Deck-<yyMMdd>.pptx | diff - <task>/deck.md   # only line 1 may differ
```

- Indent = two spaces per bullet level; `**bold**`; tables may gain/lose rows, not columns.
- Text written outside an anchor is ignored (warning). New boxes or moved content → use deck.toml.
- Then run `04-verify.md` on the output (longer text may overflow).

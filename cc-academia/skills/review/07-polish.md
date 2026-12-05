# Step 07 — Polish draft → final.md

Spawn `polisher` to refine the user's edited draft into publishable reviewer English while preserving the user's natural voice.

## Inputs
- `ongoing/<slug>/3-response/draft.md`
- `templates/reviewer-voice.md` — house style
- `style/profile.md` (if it exists — accumulated voice)
- Language and evidence rules from the knowledge base: `uv run --project "<plugin-root>" academia write resolve --task write --scope review-comment` (see `skills/_shared/running-the-cli.md`)

## Output
- `ongoing/<slug>/3-response/final.md`

## Steps

1. `Agent(subagent_type: polisher)` with a prompt containing:
   - Full paths to `draft.md`, `templates/reviewer-voice.md`, `style/profile.md`, and the output of `academia write resolve --task write --scope review-comment`.
   - Output path `ongoing/<slug>/3-response/final.md`.
   - **Output language: English**, regardless of the draft's language. If `draft.md` is in Chinese (per `review-config.md`), translate it into natural reviewer English — preserve content faithfully, invent nothing.
   - **Structure and voice:** follow `templates/reviewer-voice.md` (the path above); output format is the polisher's own (plain text).
   - **Hard rules**:
     - The hard constraint of `SKILL.md`: every substantive claim in `final.md` traces to a line in `draft.md`; no new technical claim, citation, number or named method.
2. Show `final.md` to the user. Iterate on tone/length if requested.
3. When the user approves, proceed to step 08.

## Host adaptation

- **Claude Code:** use `Agent(subagent_type: polisher)` as above.
- **Codex:** read `<plugin-root>/claude-agents/polisher.md` in full, then spawn one bounded collaboration subagent with that canonical prompt plus the paths and constraints above. If collaboration agents are unavailable, the current model may execute the same prompt locally as an explicit same-model fallback. Enforce traceability/no-invention and verify `final.md` exists and is non-empty.

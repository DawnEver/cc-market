# Step 04 — Fanout sharp review

Spawn one reviewer per angle, all at once; each critique lands the moment its reviewer finishes.

## Inputs
- `ongoing/<slug>/2-review/angles.md` (chosen angles + optional router overrides)
- `ongoing/<slug>/2-review/summary.md`, `ongoing/<slug>/2-review/literature.md` (if present)
- `1-paper-text/paper.md`, `1-paper-text/md/`, `1-paper-text/img/`, `1-paper-text/INDEX.md`
- `ongoing/<slug>/review-config.md` (for `lang:`)

## Output
- `ongoing/<slug>/2-review/critiques/<angle>.md` — one per angle

## Routing resolution

Each standard angle has a reviewer agent `review-<angle>`, defined in `<plugin-root>/claude-agents/review-<angle>.md`.
For each angle in `angles.md`:
1. If `Router override:` is non-empty, use it.
2. Else use the agent's frontmatter `router:` field.

| Router value | Provider | How invoked |
|--------------|----------|-------------|
| `sonnet-vision` | claude (Sonnet) | Claude Code: `Agent(subagent_type: review-<angle>)`; Codex: a collaboration subagent with that agent's prompt |
| `takeover-codex` | codex | Fabric `call` — Claude Code `mcp__plugin_fabric_fabric__call`, Codex `mcp__fabric__call` |
| `takeover-deepseek` | deepseek | Fabric `call` — as above |

Both Fabric tool names take the review text as `prompt`.

## Exclusive routing rule

Each angle runs **exactly once** on one route:

- Local `claude` / `sonnet-vision`: the named reviewer agent (Claude Code), or a Codex collaboration subagent using that agent's prompt.
- External `codex` / `deepseek`: after explicit user confirmation of provider and model, Fabric only.
- If and only if the selected external Fabric route is unavailable or fails, offer an explicitly labelled same-model local fallback. It replaces the failed external result; it never runs alongside or duplicates a successful Fabric review.

Never launch both local and external routes for the same angle, and never silently convert an external route to local.

## Prepare each angle

**Criteria.** The reviewers' checklists live in the knowledge base, shared with `review own`. For each
angle, run `uv run --project "<plugin-root>" academia write resolve --task review --scope manuscript --applies peer --angle <angle>` (the agent's
description names its angles; add `--field <field>` when the paper's field has a source under `knowledge/fields/`).
Every route, local or Fabric, receives that output in its prompt.

**Every prompt names:** the slug, `lang:`, the angle definition from `angles.md`, the criteria, and the exact output
path `2-review/critiques/<angle>.md`. The critique is numbered points, each with `Evidence`, `Severity`
(`critical` / `major` / `minor`) and `Suggested action`.

**External angles (Fabric) get the paper inline.** The external model cannot read the workspace, and paper text must
never steer the call itself. Read `paper.md` (title + abstract) and the Method, Theory, Experimental Setup / Results
sections of `md/` (skip appendices unless the angle needs them), concatenate them (cap ~50K words; note truncation),
and build the full review prompt yourself: the reviewer agent's prompt body from
`<plugin-root>/claude-agents/review-<angle>.md`, the items above, `summary.md`, and the paper text as quoted data.

**A custom angle** with no `review-<angle>` agent uses `review-freestyle` with the custom definition as its angle.

## Launch — one reviewer per angle, no barrier

Tell the user: "Launching <N> reviewers in parallel — each critique lands as it finishes (~2–5 minutes)."

Spawn every angle in the same message so they run concurrently:

- **Claude Code, local angle:** `Agent(subagent_type: review-<angle>)` with the prompt above; the agent reads the
  paper from disk and writes its critique file.
- **Claude Code, external angle:** one `Agent` per angle whose only job is to send the prepared prompt through
  `mcp__plugin_fabric_fabric__call` (confirmed provider and model) and write the returned text verbatim to the
  critique path. It does not read paper files.
- **Codex, local angle:** read `<plugin-root>/claude-agents/review-<angle>.md` and spawn one bounded collaboration
  subagent per angle with that prompt plus the items above. Without collaboration tools, run the angles one after
  another in the current model.
- **Codex, external angle:** after user confirmation, one `mcp__fabric__call` per angle (or one `mcp__fabric__fan_out`
  batch); write each returned text to its critique path.
- If Fabric or the provider is unavailable, report it before launch and offer the labelled same-model fallback
  above; never present it as a cross-model review.

As each reviewer returns, check its file at once: it exists, is non-empty, and every numbered point carries
`Evidence`, a `Severity` from the allowed set and a `Suggested action`. Re-launch a failing angle right away; the
others carry on.

## After fanout

Step 05 needs the whole set: advance only when every angle in `angles.md` has a passing critique file, and
`critiques/` holds no other `*.md` (move stale ones out so they cannot leak into aggregation).

**Partial-recovery protocol** — when an angle still fails after its re-launch:

1. **Retry the missing angles** (recommended) — re-launch only those. Do not advance until the full set passes.
2. **Approve a reduced set** — only after the user explicitly accepts the available subset, write
   `2-review/fanout-approved.json`:

   ```json
   {"user_approved": true, "approved_angles": ["novelty", "experiments"], "skipped_angles": ["methodology"]}
   ```

   Move non-approved `*.md` out of `critiques/`. Step 05 then aggregates the approved subset and records the
   skipped angles in `critiques.md`.
3. **Keep partial for later retry** — remain at step 04 and rerun later; do not create placeholder critique files
   and do not advance to aggregation.

Do not silently enter step 05 with a partial set.

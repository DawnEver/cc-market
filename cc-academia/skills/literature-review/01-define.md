# Step 01 — Define topic & scope

Define the research topic and scope interactively.

## Steps

1. **Derive slug** from topic name (lowercase, non-alphanum → `-`).

2. **Ask the output language** (`AskUserQuestion`; Codex: ask in chat): English (default)
   or Simplified Chinese (`zh-CN`); any other BCP 47 tag is accepted. If the user already wrote the
   request in Chinese, still ask — do not infer. See `SKILL.md` § Output language.

3. **Create workspace**:
   ```bash
   uv run --project "<plugin-root>" academia read init "<topic>" --language <tag>
   ```
   Creates `ongoing/<slug>/` with its stage directories, `workspace.toml` (providers,
   output language, Zotero collection) and skeletons of `research_brief.toml` and
   `queries.toml` that show every field of their schema.

4. **Fill in the brief with the user**, in `research_brief.toml`:
   - `original_request` — the user's question in their own words
   - `research_objective` — focused, answerable statement
   - `inclusion_criteria` / `exclusion_criteria` — what makes a paper eligible / disqualifies it
   - `[constraints]` — `year_from`, `year_to`, `content_types`, `preferred_venues`. **The one
     place the review's year range lives**: every query of every provider inherits it (a
     query may narrow it for itself in `queries.toml`). Propose reasonable defaults; unset
     means no bound.
   - `[existing_references]` — the project's own reference list, so screening never
     re-judges a paper the manuscript already cites: `dois = [...]` and/or `bibtex =
     ["../paper/refs.bib"]` (relative to the workspace), and `action = "drop"` (default:
     kept out of the screening packets, listed in `search/known_references.jsonl`) or
     `"mark"` (kept in, flagged `known_reference`). Ask whether the project has a
     reference list; skip the table when it has none.
   - `[[concepts]]` — taxonomy. Each: `concept_id`, `role` (`must` | `should` | `context` |
     `evidence` | `exclude`), `term`, `synonyms`, `rationale`, `source`, `selected`
   - Free-text fields in the output language; `concept_id`, `role` and search `term`/`synonyms` stay English.

5. **Show concept table** as keyword grid. Let user edit. Iterate until satisfied.

6. **User confirms** the brief in conversation. That confirmation is the gate.

7. Proceed to step 02 (search).

## Existing workspace

If `ongoing/<slug>/` already exists, present current state and ask: continue, revise, or start fresh.

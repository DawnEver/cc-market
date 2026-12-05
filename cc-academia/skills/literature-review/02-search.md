# Step 02 — Unified search & AI screening

AI generates queries → the CLI runs the search → AI screens the abstracts in packets.

## Steps

1. **Read the brief**. Extract concepts with `selected: true` and `role` in `[must, should, context]`.

2. **Generate Boolean queries** from concept taxonomy. Optionally review them with the canonical prompt in
   `<plugin-root>/claude-agents/literature-query-reviewer.md`:
   - **Claude Code:** invoke the `literature-query-reviewer` named agent.
   - **Codex:** read that prompt, then spawn a collaboration subagent with the brief and proposed queries. If collaboration tools are unavailable, run the same prompt in the current model; do not silently skip review.
   - Treat the prompt file as the single source of truth. Require one result for every `query_id`, reject duplicate/unknown IDs, and require `verdict`, `issues`, `suggested_fix`, and `rationale` before applying suggestions.

3. **Present queries** to the user; on their OK write `ongoing/<slug>/queries.toml`: one
   `[[queries]]` per query with `query_id`, `expression`, `purpose`, `enabled`,
   `concept_ids`. The year range comes from the brief's `[constraints]`; set `year_from` /
   `year_to` / `content_types` / `sort` on a query only to narrow it for that query.

4. **Probe** (optional but recommended):
   ```bash
   uv run --project "<plugin-root>" academia read search --topic <slug> --probe-only
   ```
   Shows hit counts per query and provider. Adjust queries if needed, then re-run.

5. **Full search** — probe → search → dedupe → existing references set aside → screening packets:
   ```bash
   uv run --project "<plugin-root>" academia read search --topic <slug> [--packet-size 100]
   ```
   - It prints one path per packet (`screening/packets/packet_NNN.jsonl`). Change the size
     without searching again: `academia read packets --topic <slug> --size <n>`.
   - A provider that refuses the account (HTTP 429 rate limit, rejected key, spent quota)
     is reported with a `fix:` line — the key variable to set (e.g. `S2_API_KEY`), a retry
     with a longer `--delay`, or `--provider` to leave it out. Relay it to the user; never
     present the remaining providers' results as the whole literature without saying so.
   - Options the user can choose instead of the whole pipeline, each one stage on its own:
     - probe one query file against one provider (default `openalex`), optionally one query:
       `academia read probe --queries <file> --out <dir> [--provider <name>] [--query-id <id>]`
     - deduplicate and rank candidate JSONL files the user already has (repeat `--input`):
       `academia read dedupe-rank --input <jsonl> [--input <jsonl> ...] --out <dir>`

6. **AI screens every packet** using the canonical prompt in
   `<plugin-root>/claude-agents/literature-abstract-screener.md`:
   - Use the packets the CLI emitted; never invent, drop or re-split candidates by hand. Process independent packets in parallel when the host supports it.
   - Pass the workspace output language (`SKILL.md` § Output language) with each packet: free-text reasons/explanations in that language, every JSONL key and decision enum unchanged.
   - **Claude Code:** invoke one `literature-abstract-screener` named agent per packet.
   - **Codex:** read the canonical prompt and spawn one collaboration subagent per packet, subject to the available concurrency limit. If collaboration tools are unavailable, process packets sequentially in the current model with the same prompt.
   - Save each response as JSONL. `import-screening` validates JSONL shape, field values, duplicate/unknown IDs, and exact candidate coverage before writing merged output. Retry an invalid packet once with the reported validation errors; if it remains invalid, stop and report it rather than partially importing results.

7. **Import screening results**:
   ```bash
   uv run --project "<plugin-root>" academia read import-screening --topic <slug> --batch <batch_001.jsonl> --batch <batch_002.jsonl> ...
   ```

8. **Report stats**: total, included, maybe, excluded, already cited. Show top candidates. Proceed to step 03.

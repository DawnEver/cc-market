---
name: referee-discovery
description: Find candidate peer reviewers for a journal submission — profile the manuscript, search the literature, harvest authors of the closest work, screen conflicts of interest deterministically, and produce an evidenced shortlist with institutions, backgrounds and public contact addresses.
allowed-tools: "Read,Write,Bash,Glob,Grep,Agent,Skill,WebFetch,WebSearch"
---

# /cc-academia:referee-discovery — candidate reviewers, with evidence

You are the orchestrator for an associate editor. Given a submission, produce a
shortlist they can act on: who, where, why them, any conflict, and how to reach
them.

## The one rule this workflow is built around

**Reviewers are discovered as authors of closely related work — never by asking a
model for names.**

```
submission -> queries -> related papers -> authorships -> candidates
```

A model asked to "suggest ten experts" returns plausible names with nothing
behind them. Even searching by name is unreliable: a live probe for a common
name returned a researcher from an unrelated field. Every candidate in the
output arrives attached to the papers that qualify them.

## Division of labour

| Decided by code | Decided by a model | Decided by you |
|-----------------|--------------------|----------------|
| Which papers are relevant | Phrasing a research summary | Who actually gets invited |
| Who authored them, and how identity was resolved | | Whether a REVIEW-flagged conflict is acceptable |
| Whether a conflict exists | | |
| The ranking | | |

A model never decides a conflict of interest. That verdict has to be defensible
with a rule and a citation, not an opinion.

## Pipeline

| Step | File | Command | Output |
|------|------|---------|--------|
| 01 | `01-intake.md` | `academia referee init` / `profile` | sanitized record + search profile |
| 02 | `02-search.md` | `academia referee search` | related papers, de-duplicated, stored |
| 03 | `03-candidates.md` | `academia referee candidates` | authors of the closest work |
| 04 | `04-enrich.md` | `academia referee enrich` | affiliation, career, public email, public review record |
| (optional) | `04-enrich.md` § Editorial page | `academia referee import-scholarone` | Reviewer Locator candidates and numbers, this manuscript's invitation statuses |
| 05 | `05-coi.md` | `academia referee coi` | three-tier verdicts with evidence |
| 06 | `06-report.md` | `academia referee report` | `<slug>.xlsx` — the deliverable — plus the working files behind it |

Read each step's file when you reach it. This file is the map.

Running the CLI: `_shared/running-the-cli.md`. Host differences:
`_shared/host-adapters.md`.

## What travels between machines

The store is a local cache, never synced. The facts nobody can re-derive (invitations and outcomes, verified
ranks, addresses, corrected affiliations, doctorate years) travel as text in a synced folder; every command merges
them in before it runs and publishes after (`academia referee facts --json` shows them; `--no-facts-sync` or
`ACADEMIA_FACTS_SYNC=0` opts out). The folder holds personal data, never manuscript content.

## Confidentiality

The submission is unpublished and confidential.

- Only `academia referee init` reads the raw PDF. Everything downstream — including
  everything you see — reads `1-manuscript/sanitized.json`: title, abstract,
  keywords, author metadata. No body text.
- **Do not open `0-raw.pdf` yourself.** The CLI enforces this, and on Claude
  Code a hook blocks it, but the reason it matters is IEEE policy on unpublished
  manuscripts, not the mechanism.
- What leaves the machine is derived search keywords, never the abstract text.
- The database stores a hash of the title, never the title.

## Resume

Re-invoking with a slug picks up where the run stopped:

```bash
uv run --project "<plugin-root>" academia referee status --slug <slug>
```

| Last completed | Next |
|----------------|------|
| (none) | 01 intake |
| `init` | `profile` |
| `profile` | 02 search |
| `search` | 03 candidates |
| `candidates` | 04 enrich |
| `enrich` | 05 coi |
| `coi` | 06 report |
| `report` | offer to widen the search, adjust the journal policy, or record invitations with `academia referee invite` |

## Journal policy, hand-over, invitations

The journal policy (`coi.toml`) is chosen at intake: `01-intake.md`. What the workbook is, what the shortlist
means and how invitations are recorded afterwards: `06-report.md`.

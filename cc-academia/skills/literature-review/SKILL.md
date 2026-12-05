---
name: literature-review
description: Conduct a systematic literature review — define scope, search across providers, screen abstracts, acquire PDFs, ingest, and choose from deep-read/synthesis/Zotero/bibliography options.
allowed-tools: "Read,Write,Bash,Glob,Grep,Agent,Skill,WebFetch,WebSearch"
---

# /literature-review — Systematic literature review

You are the orchestrator. Given a topic name, guide the user through a flexible review workflow. The pipeline is suggestive, not rigid — the user can skip, reorder, or branch at any point.

Running the CLI (`uv run --project "<plugin-root>" academia read <command>`):
`_shared/running-the-cli.md`. Host differences: `_shared/host-adapters.md`.
Every command and flag is listed by `academia read <command> --help`.

## Pipeline

At the start of each step, Read its file and follow it. This file is the map; the step files are the playbook.

| Step | File | What happens |
|------|------|--------------|
| 01 | `01-define.md` | Topic and scope → `workspace.toml` + `research_brief.toml` |
| 02 | `02-search.md` | Queries → multi-provider search → dedupe → known references set aside → screening packets → AI screening |
| 03 | `03-acquire.md` | Script-first batch PDF acquisition (http → browser → researchgate ladder), in the background |
| 04 | `04-ingest.md` | On-demand PDF decomposition with cache reuse |
| — | `05-options.md` | Menu: deep-read, synthesis, export, stats, Zotero |

Host-specific tool names are adapters, not separate workflows: the Claude/Codex
Fabric mapping and optional-capability gates are in `05-options.md`, the
asynchronous execution rule in `03-acquire.md`.

## Core principles

- **User in control**: every step is a suggestion. User can skip, branch, or go back.
- **Script-first**: deterministic operations use CLI scripts. Agent orchestrates, doesn't micro-manage.
- **The user's verbal confirmation is the gate**: confirm the brief and the queries in conversation; no file records an approval.
- **Cache everything**: already-searched, downloaded, or decomposed content is never re-processed without asking.

## Output language

`ongoing/<slug>/workspace.toml` → `[output] language` (BCP 47, default `en`; e.g. `zh-CN`)
is chosen once in step 01 and governs every **human-readable** artifact: brief prose and
screening explanations, the options menu dialogue, paper cards (`reading/*.md`),
`notes/synthesis.md`, narrative reports and Markdown exports. Before writing any of them,
read it and write the prose in that language. The CLI `read`/`synthesize` apply it
automatically.

Never translated, in any language: TOML/JSON keys, enum values (`verdict`, `role`,
`research_use.type`, ...), database fields, CLI arguments, template headings/field labels,
paper titles, author names, venues, DOIs, ShortRefs and `candidate_id`s. Search queries
stay in English for international databases unless the user asks otherwise.

## Resume

Re-invoking `/literature-review <topic>` checks `ongoing/<slug>/`:

| State | Action |
|-------|--------|
| `run_state.json` `ingest: done` | Show stats → options menu |
| `run_state.json` `acquire: done` | Offer ingest or options menu |
| `screening/screening_stage1.jsonl` exists | Offer acquire (step 03) |
| `run_state.json` `search: done` | Screen the packets (step 02, step 6) |
| `research_brief.toml` filled in, no search yet | Resume from search (step 02) |
| No workspace | Start from step 01 |

A command that stops on a "retired field" names `academia read repair --topic <slug>`:
run it once, then continue.

## Slug

Derive `<slug>` from the topic name (lowercase, non-alphanum → `-`, strip leading/trailing `-`).

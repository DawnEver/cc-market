# Running the cc-academia CLI

Read this once; every playbook references it rather than repeating it.

## Resolve the plugin root

The loaded workflow lives at `<plugin-root>/skills/<skill>/SKILL.md`; derive
`<plugin-root>` from that path and substitute its absolute value below. This is
skill-relative resource resolution, not configuration. Do not read or create a
plugin-root environment variable. Quote the path because installations may
contain spaces.

## The invocation

One command, `academia`, with one subcommand per task:

```bash
uv run --project "<plugin-root>" academia <task> <command> [flags]
```

| Task | Commands for |
|------|--------------|
| `read` | the systematic literature review |
| `write` | writing checks, run from the manuscript project root |
| `review` | manuscript review ingest and status |
| `referee` | reviewer discovery |
| `docx` | the Word <-> Markdown round trip |
| `slides` | PowerPoint decks |
| `doctor` | the installation check (no command) |
| `db` | the scholarly database: `academia db init`, `academia db stats`, `academia db vacuum` |

`academia <task> --help` lists a task's commands; `academia --version` names the version.

Why `--project` rather than a bare `academia`: the playbook and the code it
calls are in the same tree and therefore the same version. Nothing has to be
installed, checked or pinned. This is the reason there is no lock file or
version check anywhere in this plugin.

## First run

`uv` resolves and caches the environment on first use (a few seconds), then it
is instant. If the environment ends up on a synced folder, set
`UV_PROJECT_ENVIRONMENT` to a local path first — see `AGENTS.md`.

## Checking the installation

```bash
uv run --project "<plugin-root>" academia doctor
```

Reports the active plugin root, which config directory is in effect, whether a
user override is shadowing the defaults, where the database lives, and which
optional extras are installed. Run it first when something behaves unexpectedly.

## Machine-readable output

Every command accepts `--json`, which writes a structured payload to **stdout**
while human progress goes to **stderr**. Parse the JSON; do not scrape the log.
Every command also accepts `-v/--verbose` for more progress on stderr.

## Errors and exit codes

A refusal prints its cause and, when there is one, the way past it, on stderr:

```text
error: <cause>
fix: <remedy>
```

Follow the `fix:` line; it names the command or flag to run. Exit codes are part of the contract:

| Code | Meaning |
|------|---------|
| 0 | success |
| 1 | the check ran and found something (lint hits, figure issues, failed syncs) |
| 2 | usage error — bad arguments, missing workspace or file, a step not yet run |
| 3 | external failure — a source API down, rate limited or blocked; Word, PowerPoint, Ghostscript or texcount failed |

A `3` is worth retrying later or after fixing the named program; a `2` never is.

## Optional extras

Some commands need dependencies that are not installed by default:

| Extra | Needed for |
|-------|-----------|
| `acquire` | HTTP PDF download |
| `browser` | publisher sites that require a real browser |
| `pdf` | PDF decomposition and manuscript ingest |
| `docx` | `academia docx` (Word round trip) |
| `slides` | `academia slides` (PowerPoint decks) |
| `plot` | `academia read stats --topic <slug> --plots` |
| `zotero` | the Zotero bridge |
| `ai` | deep-read and synthesis through litellm |

Install with `uv sync --project "<plugin-root>" --extra <name>`. If a
command needs one, it says so by name rather than failing obscurely.

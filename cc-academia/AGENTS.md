# cc-academia

Four research tasks over one library and one knowledge base: **read** the
literature, **write** a manuscript, **review** a manuscript (your own draft or
someone else's submission), and **referee** a submission (reviewer discovery for
a journal editor).

> **Principles only.** Operating instructions — commands, flags, troubleshooting —
> live in the skill playbooks under `skills/`. Principles and operations stay
> apart; when they disagree, the playbook is authoritative for *how* and this
> file is authoritative for *why*.

## Layers

Dependencies point downward only; `tests/test_layers.py` enforces it.

| Layer | Packages (`src/academia/`) | Holds |
|---|---|---|
| L0 | `core` | paths, errors, HTTP, text, models, seniority ranks, country codes |
| L1 | `documents`, `sources`, `store` | PDF, TeX and Markdown parsing, manuscript records, PDF acquisition, Word and PowerPoint round trips (`documents.docx`, `documents.slides`); scholarly APIs; the SQLite store |
| L2 | `knowledge`, `check`, `figure` | knowledge resolution; data-driven manuscript checks; the figure library (both read `knowledge`) |
| L3 | `read`, `write`, `review`, `referee` | the four tasks; they never import each other, so what two of them share moves down a layer |
| L4 | `cli` | the one console script `academia <task> <command>`: `dispatch` builds the parser from each task module's `register(sub)` and owns `--version`, `--json`/`-v` and the error contract (`error:`/`fix:`, exit 2 usage, 3 external); `academia-zotero-mcp` (the Zotero MCP launcher) stays separate |
| L5 | `skills/`, `claude-agents/`, `hooks/` | playbooks, agent prompts, host hooks |

`write` has no Python package yet: writing is orchestrated by its skill and the
`academia write` checks, which sit in L2.

## Why one plugin

The workflows share the scholarly sources, one PDF ingest, one AI backend
selection, one accumulating database and one knowledge base. Split into several
plugins, the shared playbooks would have nowhere to live and the coordination
problem would return. Writing and reviewing in particular judge a manuscript by
the same criteria, so those criteria live once, in `knowledge/`.

Shipping the library in the same tag as the playbooks that call it removes an
entire class of problem: there is no cross-repo contract, so there is no lock
file, no contract hash and no version check anywhere in this plugin. When a
change needs one, that is a signal the seam was cut in the wrong place.

## Environment

**Keep the build environment off OneDrive.** This plugin lives inside cc-market,
which syncs. Left alone, `.venv` and the pytest/ruff caches are copied
file-by-file by the sync client on every dependency change.

`~/.cache` rather than a folder under `Documents`: OneDrive's Known Folder Move
redirects Documents into the sync root on a managed machine, which is the exact
problem this avoids, and it names no institution's directory layout.

Point uv at local disk — **per shell, not globally**:

```powershell
$env:UV_PROJECT_ENVIRONMENT = "$HOME/.cache/cc-academia/venv"
```

```bash
export UV_PROJECT_ENVIRONMENT="$HOME/.cache/cc-academia/venv"
```

Do **not** `setx` it. The variable names a path, not a policy, so a machine-wide
value would make every uv project on the machine share this one environment.
`.claude/settings.json` sets it for agent sessions in this directory, which is
the scope that actually matches.

The accumulating SQLite database defaults to local disk for a harder reason: a
sync client corrupts database files. `ACADEMIA_DB` may be moved, but never onto a
synced folder.

## Configuration layering

Defaults ship in `knowledge/`; personal customisation overrides them. Neither forks the
other.

| Variable | Default | What it controls |
|----------|---------|------------------|
| `ACADEMIA_CONFIG_DIR` | unset | user overlay: `coi.toml` replaces `knowledge/common/policy/coi.toml`; `journals/<slug>.toml` replaces `knowledge/venues/<slug>/policy/coi.toml` |
| `ACADEMIA_LENS_DIR` | `knowledge/fields/*/lens.toml` | domain appraisal lenses (`<id>.toml` here wins) |
| `ACADEMIA_DATA_ROOT` | `~/cc-academia-data` | where workflow data live |
| `ACADEMIA_DB` | the platform's local application-state directory (`%LOCALAPPDATA%\cc-academia` on Windows, `~/Library/Application Support/cc-academia` on macOS, `$XDG_DATA_HOME/cc-academia` on Linux) | the accumulating store. Never under `Documents` or any folder a person would sync: WAL-mode SQLite and a file-level syncer corrupt each other |
| `ACADEMIA_CONTACT` | unset | polite-pool address for OpenAlex, Crossref, ORCID |
| `ACADEMIA_FACTS_SYNC` | off | `1` exports the portable facts (§ The store is a cache) |
| `ACADEMIA_FACTS_DIR` | `cc-academia-facts` under the data root when export is on, else under home | the portable-facts folder; named, never guessed |
| `ACADEMIA_DEVICE` | the host name | this machine's facts subdirectory |

A file present in the override directory wins; anything absent falls back here.

## Source hierarchy — established by probing, not by documentation

| Need | Primary | Why |
|------|---------|-----|
| Institutions, countries, career timelines | OpenAlex | the only source returning ROR-linked institutions with ISO country codes and a per-author affiliation year series. CC0, so it may be cached |
| Relevance inside IEEE venues | IEEE Xplore | best ranking for its own catalogue, and a persistent author id for free |
| Degrees and alma mater | ORCID | the only structured source, filled for roughly 30% of this field |
| Open-access PDF links | Semantic Scholar, arXiv | S2 needs a key; arXiv links are the most reliable |
| CS venue coverage | DBLP | complete, metadata only |
| Journal articles per year, and the author position on each | Scopus | the only source that returns the **ordered** author list, which makes "first-author papers" a count rather than an estimate. Keyed and quota-limited, and it carries neither abstracts nor index terms, so it is named explicitly and never joins a default multi-source run |

Two findings that shaped the design:

- **IEEE search returns no affiliations and no index terms.** Institutions and
  controlled vocabulary must come from OpenAlex.
- **Semantic Scholar's author endpoints answer an unauthenticated call with HTTP
  429.** They are a keyed extra, never a dependency.

Re-record the fixtures with `scripts/record_fixtures.py` when a source changes
shape. The test suite never touches the network, so a broken API breaks the
recording step rather than the build.

## Identity — never by name

Researchers are resolved by ORCID, then OpenAlex id, then IEEE author id, then
Scopus author id, then Semantic Scholar id. Name matching is banned as an
identity mechanism: a live probe for a common name returned a researcher from an
unrelated field. Where confidence is low it is carried into the output and
marked, not hidden.

### A name may propose an id; it can never be one

Bibliometric work has to attach a publication record to a person a *record*
names — a thesis repository offers a name, a graduation year and a supervisor,
and nothing else. That does not reopen the rule above, because what gets stored
and matched is still an id.

A Scopus author id is a persistent identifier of the same kind as an IEEE one.
Searching a name is how a candidate is *found*; **accepting** it requires stated
corroboration — a document shared with someone the record itself names, such as
that supervisor. A profile no corroboration supports is not a candidate. Two
supported equally are refused rather than ranked, and the caller reports
*ambiguous*, because guessing attaches one person's publication record to
another, and a missing count is recoverable in a way a wrong one is not.

An uncorroborated profile enters at the `name_only` rung — the same
low-confidence rung the store already uses — so nothing on this path can mint
identity from a name. `sources/scopus.py::admit_candidate` is the one place a
proposal becomes a belief.

Where even that cannot settle it, a person decides, and the decision is a
*stated fact* that travels like the others (see `store/facts.py`): a machine
that never saw the search inherits the answer instead of re-guessing it. Only
the decided ones travel — a matched profile comes back by re-running the match.

## Conflicts of interest are decided by code

No model ever decides whether a conflict exists. Every verdict carries a rule and
its evidence, because an editor may have to justify a rejection in writing.

A `BLOCK` sets the score to negative infinity rather than deducting points.
Blending "expertise 95, conflict −20" into 75 is how a disqualified reviewer ends
up on a shortlist.

A clean result is always worded **no detected conflict** — never "no conflict".
A bibliographic database cannot prove the absence of a personal, financial or
competitive relationship.

## Eligibility is policy, not expertise

Whether someone *could* review a manuscript and whether the invitation is worth
sending are separate questions, and they are answered separately: expertise is a
score, eligibility is a gate.

Every eligibility rule — the activity window, the doctoral year-of-study floor,
the seniority floor and related-journal evidence — is a key in
`knowledge/common/policy/coi.toml` with its own `off` / `prefer` / `require` mode. A `require`
failure sets the score to negative infinity for the same reason a `BLOCK` does.
A `prefer` failure only annotates and feeds one score component, so an editor
can see it and disagree.

IEEE journals share one shipped policy in `knowledge/common/policy/coi.toml`; their journal
files identify the venue rather than duplicate thresholds. Personal exceptions
belong in the user's configuration overlay, not in the shipped policy.
Address coverage is measured separately for invitable and excluded candidates,
with configurable targets; pooled coverage cannot establish shortlist readiness.

Missing evidence always passes. No publication years, no stated enrolment year,
no invitation history — each is a gap in public data. A rule that fired on
absence would remove the people with the thinnest public records rather than the
people the policy is about, and the invitation-based rules are therefore inert
on a fresh store, by design.

## The store is a cache; five facts are not

Everything in the database comes back by re-running the pipeline — papers,
authorships, resolved identities, OpenAlex affiliations, yearly output. Five
things do not, because a person paid to establish each one: **invitations and
their outcomes, a rank read off a page, an address found on a page, a corrected
affiliation, and doctorate years.** Every one of them carries the URL that
stated it.

Those five can be exported as line-oriented JSON, under one directory per
device, into whatever folder `ACADEMIA_FACTS_DIR` names.

**Export is off unless `ACADEMIA_FACTS_SYNC=1`, and it never picks the folder
for you.** These files hold real people's addresses and employment. Copying them
into a cloud folder — an institutional OneDrive above all — is a decision about
someone else's personal data, and a default that made it silently would be
wrong however convenient it is. Import merges every device's files;
export only ever writes this device's. Two machines therefore never write the
same path, so a folder syncer has no conflict to resolve, and a "conflicted
copy" left behind by one is still read.

**The database itself is never synced.** It is SQLite in WAL mode, whose
consistency depends on the `-wal` sidecar matching the main file; a file-level
syncer uploads them independently and the failure mode is a silently mixed pair,
not an error. `paths.database_path()` deliberately resolves outside the data
root for this reason.

Anything added to the portable set must be a *stated* fact with a source, and
merging it must be idempotent — automatic sync runs on every command, so a
non-idempotent merge grows the store without bound. One already did: an
affiliation with a NULL `year_from` cannot be matched by `ON CONFLICT`, because
SQLite treats every NULL as distinct, and re-importing turned 23 people into
458k rows.

## Geography, not ethnicity

Cross-region separation operates on the candidate's **current affiliation
country**. Nothing is inferred from a name. A Chinese researcher now at Stanford
counts as US: more accurate, and it avoids profiling reviewers by ethnicity — a
proxy that is unreliable and that an editor could not defend. Unknown is neutral.

## Contact addresses are found, never generated

Published corresponding address, institutional page, lab page, public ORCID —
each recorded with its source URL and a confidence. Nothing else. A guessed
address either bounces or reaches a stranger and the editor cannot tell which, so
absent is reported as `not_found`.

Automatic discovery reaches roughly a fifth of candidates in IEEE-adjacent
engineering, which was measured rather than assumed. The rest come back through a
worklist an editor or agent resolves by searching — and they hand back **the URL,
never the value**. The tool fetches the page and extracts, so "found, never
generated" holds even with a model in the loop, and a search snippet that has
gone stale cannot become an invitation.

## A blank field beats a confident wrong one

Repairing page rendering must not relax attribution: initials-based contact
matches stay weak, and multiple matching addresses stay unresolved.

Academic rank is stated by a source or left `unknown`. It is never inferred from
a publication record, and it is not scraped out of arbitrary HTML: reading it
from the text around a name on a staff page was implemented and then removed,
because it called an associate professor an MSc student and a full professor
unknown.

An editor acts on these fields. A wrong rank means a good reviewer is dropped and
nobody ever sees why, whereas a blank one is visibly a question. This is the same
reason `unknown` is neutral everywhere else — geography, seniority, education —
rather than counting against anyone.

## Manuscript confidentiality is enforced in the tool

Codex may not support Claude Code's hooks, so a permission rule can never be the
only lock. The CLI itself never emits manuscript body text — only
`sanitized.json`. `hooks/guard-manuscript.mjs` is a second lock on the Claude
side, and a prompt instruction is not a lock at all.

External searches carry derived keywords, never the abstract. The database stores
a hash of the manuscript title, never the title.

## Two hosts, one playbook

The library derives its immutable plugin root from its own module path. A
playbook resolves `<plugin-root>` from the loaded skill path; no host-specific
environment variable participates. Genuine host differences are collected in
`skills/_shared/host-adapters.md`.

The repository-level `scripts/release.sh` is the only version writer: it bumps the
Claude manifest and regenerates the Codex artifact. This plugin's
`scripts/release.py --check` and `tests/test_manifests.py` are read-only drift guards.
Never hand-edit a version.

## One knowledge base

`knowledge/` is the single public source of writing rules, review criteria, venue
parameters and field lenses; its model (sources, objects, scope, forms, jurisdiction)
is `knowledge/README.md`. `academia write resolve` merges the sources a project
names and rejects an item written outside its jurisdiction, naming where it
belongs.

- Data, not code: a word list, threshold or choice lives once in `knowledge/`;
  `src/academia/check/` holds mechanisms only. A new check is a rule row naming
  `lint:<id>`, an implementation listed in its module's `CHECKS`, and positive and
  negative tests; `tests/knowledge/test_resolve.py` fails when either side is missing.
- Shared criteria, distinct roles: the `review-writing` agent (the author's
  review, target `own`) and the other `review-*` agents (target `submission`)
  read the same `criteria.tsv` files; only their procedures differ. The English
  polisher reads the `review-comment` rules, not a private checklist.
- Project knowledge (one paper's facts, numbers, vocabulary, decisions) lives in
  `<paper>/.academia/`, outside the package, like every other confidential
  workspace.
- No source quotes an unpublished manuscript; an example drawn from one is a
  marked paraphrase (`knowledge/README.md`, Unpublished text). Tests use synthetic
  sentences and numbers only.
- Subprocesses spawned by the writing checks (texcount) pass `CREATE_NO_WINDOW`
  on Windows.

## Agent naming

All tasks ship in one plugin, so agent names carry a role prefix: `literature-*`
for reading (`literature-paper-reader`, `literature-abstract-screener`,
`literature-query-reviewer`), `review-*` for every review angle
(`review-novelty`, `review-methodology`, `review-experiments`,
`review-significance`, `review-freestyle`, `review-writing`) and `polisher` for
the English reviewer comments. A collision would silently route work to the wrong
reviewer.

Workspace directories under the data root keep their names
(`literature-review/`, `manuscript-review/`, `reviewer-discovery/`): they are
user data on disk, not code names.

## Testing

TDD, and no network. External APIs are exercised through recorded fixtures under
`tests/fixtures/`; `tests/conftest.py` fails any test that opens a socket.
Fixtures are scrubbed of subscriber identity before they are written, because
this repository is public.

`tests/` mirrors `src/academia/` (`tests/documents/docx/` tests `documents/docx/`); only the
package-wide guards (`test_layers.py`, `test_manifests.py`) sit at the top. A test that needs an
optional extra opens with `pytest.importorskip(**extra("<name>"))` (`tests/conftest.py`), so a bare
`uv sync` skips it naming the extra and `uv sync --extra <name>`; the suite passes both with and
without `--all-extras`.

## Details

Progressive disclosure — read as needed:

- Workflow steps → `skills/<workflow>/`
- Running the CLI → `skills/_shared/running-the-cli.md`
- Host differences → `skills/_shared/host-adapters.md`
- Editorial policy and journal parameters → `knowledge/common/policy/coi.toml`, `knowledge/venues/<slug>/policy/coi.toml`
- Knowledge base (sources, objects, forms, jurisdiction) → `knowledge/README.md`
- Writing checks → `src/academia/check/`, skills `write`, `review`

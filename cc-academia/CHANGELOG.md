# Changelog

The version is shared by the Python package and both host manifests;
`scripts/release.py` keeps them in step and `tests/test_manifests.py` fails the
build if they drift.

## [Unreleased]

### Changed: candidates above the seniority ceiling are listed last

- `[seniority] over_ceiling = "last"` (shipped) lists them after every other invitable
  candidate; `"score"` keeps the former behaviour. Neither excludes anybody.

### Removed: dead PDF extractor and old-CSV cleanup

- `academia.read.extract` (`extract_text_from_pdf`, `extract_sections`) is gone; nothing called it.
- `referee` report writing no longer deletes the six detail CSVs only older versions wrote.

### Breaking: no approval identity in the download queue

- `academia read acquire --approved-by` is gone, as are the `approved_by` parameter of
  `run_acquire` / `approve_download_queue` and the `confirmed_by_user` parameter of
  `write_download_queue`. The user's confirmation in conversation is the gate.
- Queue items no longer carry `approval: {approved_by, approved_at}`; an approved item carries
  `approved: true` and `approved_at`. `screening_confirmation.confirmed_by` is gone.
- A `download_queue.json` still carrying those fields stops with `fix: run once: academia read
  repair --topic <slug>`; repair rewrites it once (an item's `approval.approved_at` becomes its
  `approved_at`).

### Breaking: one CLI (refactor batch 4)

- One console script, `academia <task> <command>`, invoked as
  `uv run --project "<plugin-root>" academia <task> <command>`. The six hyphenated scripts are gone,
  with no aliases: `academia-read X` is now `academia read X`, and likewise `academia-write`,
  `academia-review`, `academia-referee`, `academia-docx`, `academia-slides`. `academia doctor` and
  `academia db` are unchanged; `academia-zotero-mcp` stays a separate script.
- Every command takes `--json` (payload alone on stdout, progress on stderr) and `-v/--verbose`;
  `academia --version` is the one version flag. `academia read` commands gained `--json`.
- Error contract: a refusal prints `error: <cause>` and `fix: <remedy>` on stderr and exits 2 (usage)
  or 3 (external: a source API, Word, PowerPoint, Ghostscript, texcount). A missing texcount now
  exits 3 (was 1); a failed Office export exits 3 (was 2). Domain code raises `UsageError` /
  `ExternalError` / `SourceError` carrying the remedy; the catch-alls in `academia read` that turned
  every exception into a bare message are gone.
- `referee.discover.run_search` is `search_profile`.
- One term for the deliverable: the invitation list. `5-shortlist/contact-list.csv` is
  `invitation-list.csv`, `contact-list-audit.csv` is `invitation-list-audit.csv`, the `referee report`
  JSON key `contact_list` is `invitation_list`, and `render_contact_list` is `render_invitation_list`.
  `referee contacts` keeps its name: it lists candidates still missing an email address. The report no
  longer deletes a stale `contact-list-audit.xlsx` left by earlier versions.

### Changed: review and literature-review playbooks (re-audit round 1)

- `review submission` steps 02 and 04 spawn plain agents (one per search or author lookup; one `review-<angle>`
  agent or Fabric route per angle), each result landed as it finishes; the nonexistent `Workflow` calls and
  `validate_workflow_output.py` are gone. Agent definitions are named `<plugin-root>/claude-agents/<file>.md`.
- Agents `literature-abstract-screener`, `literature-paper-reader`, `literature-query-reviewer` live in files of the
  same name (were `abstract-screener.md`, `paper-reader.md`, `query-reviewer.md`).

### Changed: single source of truth (refactor batch 3)

- One Markdown grammar, `documents.markdown` (block patterns, `inline_spans` / `inline_markup` /
  `escape_inline`), read by the manuscript checks and the docx transcript; `documents.docx.escape` is gone.
- docx render writes `$...$` and whole-paragraph `$$...$$` as native Word equations (`documents.omml`, shared
  with slides; `ACADEMIA_MML2OMML` replaces `ACADEMIA_SLIDES_MML2OMML`).
- `docx/render.py` split into `anchors` (the `ccxN` ids), `transcript` (the transcript grammar both ways),
  `runs`, `revisions` and `sync`; `Revision` lives in `docx.revisions`.
- One Office -> PDF ladder, `documents.office_pdf`: `academia docx pdf` gains macOS Word and LibreOffice.
- One of each: OOXML namespace table (`documents.ooxml`), extras guard (`core.extras`, naming the real
  plugin root), manuscript discovery (`documents.source.manuscript`), word count (`core.text.word_count`),
  dated output path (`core.paths.dated_output`), slides transcript grammar (`slides.mdformat`),
  facts-sync warning; the environment is read only in `core.environment` (guard test).

### Fixed: docx render

- Markdown escapes round-trip: extract and render share one escape grammar; a literal `*`, `|`, `\` or
  backtick no longer renders as a stray backslash, and table cells split only on unescaped `|`.
- A word-level hunk that differs only in whitespace keeps the original runs instead of a no-op revision.
- `render --block-section TITLE` (repeatable): changed paragraphs in the named sections (e.g. References) are
  one whole-paragraph deletion plus one insertion; word stays the global default.

### Changed: literature-review pipeline (refactor batch 9, ruling 2026-12-05)

- The hash approval mechanism is retired: no approval hashes, `require_approved_plan`,
  `allow_unapproved_plan`, evaluation gate or `confirm-brief`/`confirm-queries` texts. The user's verbal
  confirmation in the skill is the gate. Query evaluation (`search/evaluation/<provider>/query_evaluation.md`)
  is advisory only.
- One schema per workspace file, in `read/models.py`; `init` renders `workspace.toml` and skeletons of
  `research_brief.toml` and `queries.toml` from it. The brief's `[constraints]` is the one source of the year
  range and content types (a query may still narrow its own).
- New brief table `[existing_references]` (`dois`, `bibtex`, `action = "drop" | "mark"`): papers the project
  already cites are kept out of the screening packets (`search/known_references.jsonl`) or flagged
  `known_reference`.
- `search --packet-size N` writes `screening/packets/packet_NNN.jsonl`; `packets --topic <slug> --size N`
  re-splits without searching. `--delay` is now a real per-provider floor between requests.
- A provider that refuses the account (429, rejected key, quota) is reported with a remedy: the key variable
  (`PaperSource.key_env`, e.g. `S2_API_KEY`), a longer `--delay`, or `--provider` to leave it out.
- `workflow_search.run_search` is `run_search_phase`; the CLI imports `get_source` from `academia.sources`.
- **Migration**: a workspace written earlier stops with "retired field(s): ..." until
  `academia read repair --topic <slug>` is run once. It removes `approval`/`status` (brief),
  `approval`/`brief_ref`/`constraints` (queries), `defaults`/`description`/`lenses`/`pdf_store`/`parent` and
  `zotero.group_id`/`sync_notes`/`sync_attachments` (workspace), moving the retired year range and content
  types into the brief's `[constraints]` (queries.toml's wins, as it did); it also hoists a
  `screening_stage1.jsonl` an old import left inside a directory (formerly done on every `import-screening`).

### Changed: layering (refactor batch 2)

- `check/*` are library functions returning results (`prose.lint_files`, `table.lint_table_files`,
  `numbers.check_project`, `pages.page_budget`, `words.count_words`); argument parsing, project discovery,
  printing, JSON and exit codes live in `cli/write.py`.
- `documents.sentences.split` is the one format-neutral sentence splitter LaTeX and Markdown share.
- The `academia referee` parser and handlers moved from `cli/dispatch.py` to `cli/referee/`; the facts sync
  session is `store.facts.synced_session` (with `exchange` for the `facts` command); referee and literature-review
  domain helpers moved from the CLI into `referee/`, `read/` (`read.workspace`) and `documents/`.

### Changed: knowledge base (audit 2026-12-04, rulings 2026-12-05)

- Dimension `introduction.contribution-list` (`none`, `inline`, `numbered`; owner `venue,field`) replaces the
  numbered-list ban in `argument.no-enumerative-scaffolding`; `numbered` for venue `tte` and fields
  `electrical-machine-design`, `music-information-retrieval`. A dimension may name several owner kinds.
- A reviewer rule, criterion or vocabulary term may gate on a dimension in its scope (`<dimension>!=<value>`);
  `emd.contributions-not-abstract-copy` applies only while a contribution list exists, and the `main
  contributions` caution only while there is none (`introduction.contribution-list=none`).
- `resolve` checks every `related: <id>` and `rule <id>` in criteria and templates (`sentence.one-role` ->
  `sentence.one-claim`).
- Provenance holds current rulings; a retired id is written `merged:<id>`; `MAPPING.tsv` is the sole migration
  record.
- `write/SKILL.md` points to `knowledge/README.md` for the model (six forms) and to `markdown.md` for Markdown
  manuscripts; `referee-discovery/SKILL.md` keeps the map, its procedure moved into `01-intake.md` and `06-report.md`.

### Changed (breaking)

- Skill `count-tex` is now `word-count` (it counts LaTeX and Markdown manuscripts).
- `academia docx build` reads a validated TOML content file (`title`, `kept_headings`, `[[items]]`) instead of
  executing a Python module; kind `l2p` and the unused change fields are gone; the review thresholds are the
  `--kept-above` / `--edited-above` options.
- The dedicated browser profile marker is `.academia-profile` (was `.lit-review-profile`): create it in an
  existing login profile, or log in again with a fresh one. The model-list cache moved to `~/.cache/cc-academia/`.
- The cc-latex plugin is retired (no longer updated, 2026-11-24); its LaTeX checks live on here (see 1.0.0).

### Added: Word and PowerPoint tooling (moved from ai-agents cc-docx and cc-slides)

- `academia docx` (extra `docx`, skill `docx`): `extract` (docx -> anchored Markdown), `render` (patch back into the
  template; changes as `w:ins` revisions by "AI Agent" unless `--no-track-changes`), `build` (TOML content file -> clean
  document, optional colour-coded review against a baseline), `compare` (Word Compare engine), `pdf`. Code in
  `documents.docx`.
- `academia slides` (extra `slides`, skill `slides`): `inspect`, `build` (deck.toml patterns), `lint`, `preview`
  (PowerPoint + Ghostscript contact sheet), `pdf`, `extract` / `reword` (anchored wording round trip). Code in
  `documents.slides`.
- `academia docx render` tracks changes at word level by default: only changed words become `w:del` / `w:ins`,
  unchanged and deleted words keep their original runs (bold, superscript, fields), inserted words take the
  neighbouring run's formatting. `--revision-granularity block` keeps the whole-paragraph rewrite.
- `academia docx compare` / `pdf` automate a private Word process (`DispatchEx`) and never quit the user's Word;
  `compare` closes every document it opened and names a file Word cannot open.
- The console scripts honour an explicit empty argument list instead of falling back to the process arguments.
- `academia docx render` writes complete revisions: old text as `w:del` beside new text as `w:ins`; inserted and
  deleted paragraphs and table rows are revisions; author from `--author` (default `git config user.name`, never a
  fixed name); date = render time in UTC; ids unique per document. `render.render` takes a `Revision` (or None for
  a clean copy) instead of `track_changes`.
- `academia slides`: `$...$` / `$$...$$` native equations (`latex2mathml` in the `slides` extra), `table_style` on a
  pattern and `academia slides restyle`, `add_texts` / `add_images` / `add_tables`, Windows preview without
  Ghostscript (ported from ai-agents `feat/cc-slides-equations-and-explanation-order`).
- `academia doctor` reports the two extras. The standalone `scripts/*.py` entry points are gone; transcripts now
  start `<!-- academia docx extract transcript of: ... -->` and `<!-- academia slides source: ... -->`.

### Changed: author rulings 2026-12-03

- `mech.compound-hyphen`: an adjective before an established noun compound (phrase vocabulary, when
  `noun-compound`: power density, flux density, ...) stays unhyphenated ("high power density").
- New dimension `connective.contrast` (preset mingyang-bao: meanwhile): the `connective.avoid` hit names it, and it
  counts as a connective opener.
- `sentence.max-words` says rewrite, never split off a stub; new rule `sentence.no-stub-after-long`
  (lint `stub-after-long`, dimensions `sentence.stub-words` 12 and `sentence.stub-after` 30) and criterion
  `review.no-stub-after-long`.
- `sentence.relative-clause = nonrestrictive-only` notes restrictive clauses at info (an identifying clause is
  acceptable).

### Added: Markdown manuscripts

- `lint-prose`, `lint-table`, `check-data` and `word-count` read a `.md` manuscript through one format-agnostic
  parser interface (`documents.source.parse`, chosen by extension): headings as sections, IEEE numeric citation
  groups as citations, the References section excluded, image alt text as captions, `[^id]` footnotes, `$$`
  displays, pipe tables. Checks the format cannot express are reported as skipped with their reason.
- Project discovery starts from the first file named, so a draft in a subfolder finds `.academia/` above it.

### Changed (2.2.0): lessons from the lead organiser's final IEMDC 2027 tutorial proposal (2026-12-01)

- New check module `check/schedule.py` (lint `schedule`, rule `tutorial-proposal.schedule-sums`): item minutes sum
  to their part, parts to the stated teaching time, breaks to the stated breaks, and the session to the new project
  dimension `schedule.session-minutes`.
- New rules `tutorial-proposal.form-verbatim` and `tutorial-proposal.title-arc`; `objectives-audience-subject`
  allows an opening aim for the community.
- New proposal criteria `proposal.selling-points` and `proposal.delivery-evidence`.
- Tutorial-proposal template: two frames, opportunity-offer and problem-gap, both project-neutral; it no longer
  restates rules.
- `write` constraint 1: the author is the lead author; rulings name who made them; meeting notes enter
  `decisions.md` before drafting. `ruling-capture` gains "A final version arrives" (superseded rulings are rewritten,
  not kept beside the new ones).
- `test_resolve` loads the `tutorial-proposal` genre, so genre checks are covered by the registry test.

### Changed (2.1.0): general rules promoted from one paper's project layer (user approval 2026-11-29)

- `process.author-led-parts` defaults to `abstract,introduction,conclusion,outline` for every paper; the owner stays
  `project`, so a paper overrides the default with a profile row and needs none otherwise.
- New rules: `figure.placeholder-until-final` (reviewer), `document.compress-when-final` (lint `page-limit`: a
  moderate overrun is accepted while drafting) and `document.compile-read-pages` (new lint `pdf-fresh`:
  `academia write page-budget` exits 1 when a `.tex`, `.bib`, `.sty` or `.cls` beside the PDF is newer than it).
- `terms.established-precise` adds the acronym rule (defined once in the abstract and once in the introduction);
  `figure.layout-frozen` names the one-line label after the panel letter as the way to fit a changed label.
- `reference.specialty-concept-cited` also cites software tools at
  first mention; new venue dimension `reference.cite-software` (`first-mention`, `omit`), set to `omit` by
  `iemdc-2027`.
- Field vocabulary: electrical-machine-design adds DC/AC copper loss and a `peak torque` caution for continuous
  ratings; power-electronics-drives gains `prose/vocabulary/terms.tsv` (harmonic for ripple, subspace for VSD
  planes, no alpha-beta/xy loss or xy current, carrier-group and phase-angle phrases).
- Provenance: each promoted item cites its user ruling and "promoted from IEMDC project 2026-11-29 (user approval)".

### Changed (2.0.0, breaking): knowledge refactor, user review 2026-11-23

- Rules 144 -> 96 across all sources (46 checked by lint), 99 criteria. Every removed or renamed id is mapped in
  `knowledge/MAPPING.tsv` (decision column "user review 2026-11-23 P2-G1 ... P2-G7, P4-budget"); no aliases.
- Scope axis: `scope` tokens are a fixed vocabulary (`all`, the parts title/abstract/keywords/introduction/body/
  conclusion, caption, prose, table, figure kinds, review-comment, manuscript); unknown tokens are errors.
- Progressive disclosure: `academia write resolve --task write|review --scope <part>` prints one line per item an
  agent judges; `academia write explain <id>` expands one item; lint rules stay out of the index and every lint hit
  names its rule id and remedy. Budget test: every write combination <= 25 items.
- New lint checks: footnote, number-format, abstract-format, abbreviation, display-paragraph, relative-clause,
  semicolon-chain; `ieee.no-footnotes`, `ieee.numbers`, `ieee.abstract-format`, `ieee.abbreviations`,
  `terms.one-canonical`, `equation.paragraph-after-display` moved from reviewer to lint.
- The author source is now the style preset (see below); `--author` is `--preset`.
- Process rules left the knowledge base: the `write` and `review` skills carry them as hard constraints and
  steps; project dimension `process.author-led-parts` names the author-led parts.
- New dimensions: `sentence.relative-clause`, `connective.avoid`, `introduction.roadmap`, `abstract.result-sentences`,
  `conclusion.future-work`, `figure.characteristic-marks`, `process.author-led-parts`; option type `words`.
- Lint skips the definition site of a canonical term ("Full Name (ABBR)").

### Changed (1.0.0, breaking)

- The author knowledge source became the style preset (`knowledge/presets/<name>/`, profile kind `preset`,
  `--preset`): a preset holds only dimension values and recommended phrases; the remaining author rules moved to
  common (`abstract.finding-then-value`, `conclusion.future-work`, template `abstract-layers.md`) or to the `write`
  skill; skill `author-profiling` is now `style-profiling`.
- Merged the former cc-latex plugin. Manuscript writing is a workflow of this plugin: skills `write` (draft,
  revise, compress, figure, table, data), `self-review`, `field-reading`, `author-profiling`, `ruling-capture` and
  `count-tex`, agent `writing-reviewer`, and the `academia write` commands (`resolve`, `lint-prose`, `lint-table`,
  `check-data`, `page-budget`, `word-count`, `check-figure`). The Node engine was ported to Python
  (`academia write`); no Node code remains. No alias or shim keeps the old plugin name.
- One knowledge base, `knowledge/`: the writing knowledge (sources x content types), a fifth form `criterion`
  (review questions shared by self-review and the `manuscript-reviewer-*` agents), venue parameters
  (under `policy/`, below; formerly `configs/journals/<slug>.toml`; the user overlay
  `$ACADEMIA_CONFIG_DIR/journals/<slug>.toml` is unchanged) and field lenses
  (`knowledge/fields/<field>/lens.toml`, formerly `configs/lenses/`).
- The number macro is `\val{id}` (was `\num{id}`, which collided with siunitx).
- `configs/templates/polish-checklist.md` removed: the English polisher reads the `review-comment` rules of the
  knowledge base (`academia write resolve --md --scope review-comment`).

- Layered architecture, enforced by `tests/test_layers.py`: L0 `core`; L1 `documents` (was `ingest`; PDF and TeX
  parsing, manuscript records, PDF acquisition), `sources`, `store`; L2 `knowledge`, `check`, `figure`; L3 the tasks
  `read` (was `litreview`), `write`, `review` (was `msreview`), `referee` (was `reviewer`); L4 `cli`. Seniority ranks,
  country codes and `title_hash` moved to `core`; acquisition moved to `documents.acquire`.
- Tasks `academia read`, `academia write`, `academia review`, `academia referee` (were the scripts `lit-review`,
  `ms-write`, `ms-review`, `rev-disc`).
- Skills: `review` (targets `own` and `submission`, option `rerun`) replaces `manuscript-review`, `self-review` and
  `manuscript-rerun`; `referee-discovery` replaces `reviewer-discovery`. Agents: `review-novelty`,
  `review-methodology`, `review-experiments`, `review-significance`, `review-freestyle`, `review-writing`,
  `polisher`.
- How a venue handles a submission is the knowledge area `policy/` beside the objects:
  `knowledge/common/policy/coi.toml` (was `configs/coi.toml`) and `knowledge/venues/<slug>/policy/coi.toml`
  (paths API `policy_file`, `venue_policy_file`, `policy_venues`). `configs/` is gone; procedure templates
  live in the skills that use them. A LaTeX project's knowledge lives in `<paper>/.academia/` (was
  `<paper>/.claude/latex/`).

### Fixed

- `academia read read --lens <unknown>` no longer fails with an AttributeError on a missing lens.

### Added

- Literature review: workspace output language (`[output] language`, `academia read init
  --language`). Human-readable prose — briefs, screening explanations, paper cards,
  synthesis — follows it on both the agent/fabric and CLI/litellm paths; keys, enums
  and bibliographic metadata stay unchanged. Default remains English (#2).
- Reviewer discovery: a reviewing record for every candidate, from public
  sources — public peer reviews per journal and for the target journal (ORCID
  peer-review section, journals named via OpenAlex), articles over
  `[reviewing] article_window_years`, invitation load from the store, the
  closest works — and a hint-only review-record check
  (`[reviewing.record_check]`). Journal configs state their `issns`.
- `academia referee import-scholarone`: an optional saved ScholarOne Assign Reviewers
  page adds the Web of Science Reviewer Locator's candidates and numbers and
  this manuscript's invitation statuses. Anyone already invited reads
  *Already invited* and leaves the contact list. The workbook gains
  `reviewer list` and `works` sheets.
- `[retrieval] search_window_years` bounds `search` (0, the default, leaves it
  unbounded).

### Fixed

- Preserve HTML block boundaries when extracting fragmented contact addresses,
  without absorbing following headings into domains; normalize obfuscation
  after markup removal. Recognize numbered initials
  accounts only as unique weak matches, including short given-name overlaps.

### Removed

- **Everything that judged whether an invitation was answered.** Two rules and
  a score component:
  - `invitation_response`, a windowed response rate, and `unresponsive_veteran`,
    a long-career-plus-silence gate. They asked one question on two windows, so
    they agreed by construction, and on any store without a long invitation
    history both abstained — which is every store so far.
  - The veteran gate also carried its **own ten-year career threshold** beside
    `[seniority]`'s, so one axis had two numbers on it in two config tables.
    `[seniority]` now holds the only career threshold in the policy: a floor and
    a preferred ceiling on one measured figure.
  - The `reviewer_history` score component, which scored the share of past
    invitations answered. Its 0.05 is folded into `topic` (0.35 → 0.40); no
    ranking moves, because the component returned a neutral 0.5 for anyone with
    no invitation history.
  - `InvitationRecord` is gone from the candidate record — no rule reads it.

  Who was invited is still recorded, still travels between machines, and is
  still reported beside a candidate. `academia referee invite` is bookkeeping for the
  editor now, not an input to the next run's ranking.

- **`geo.bonus`.** Computed into every assessment and never read: the score uses
  the component and `scoring.geographic`, which held the same 0.08, so tuning
  `geo.bonus` changed nothing. The weight is stated once, where every other
  weight lives.
- **The second identity-confidence threshold.** 0.8 sent a candidate for
  confirmation and a separate hardcoded 0.6 added a note saying the same thing,
  so a candidate at 0.7 was flagged for a human without being told why. One
  configurable `identity.min_confidence`.

### Fixed

- **A socket error mid-response no longer kills a whole step.** `http`'s two
  request paths caught `HTTPError`, `URLError` and `TimeoutError`, which left
  the socket layer's own errors unconverted — and a `ConnectionResetError`
  (WinError 10054) is raised *after* `urlopen` has returned the response object,
  so urllib never wraps it in a `URLError` either. It escaped the callers'
  `except SourceError`, which exist precisely to record one unreachable host and
  carry on, and took an entire `enrich` run down with it — discarding the
  candidates already done. A catch-all `OSError` arm now converts them, which is
  what `is_transient` already expected to be handed.

### Changed

- **One policy for every IEEE journal.** `configs/coi.toml` is now the policy
  an IEEE run actually gets, rather than a permissive base that each journal
  file partially restated. TTE's file had carried its own copy of the activity,
  journal-floor, seniority and restricted-country rules — four numbers in two
  places — and the copy had already drifted: it narrowed the co-authorship
  window to four years, making TTE *more* permissive than the default and
  letting a collaborator from five years ago through unflagged. Journal files
  are now a registry of slugs plus the place to record a deliberate deviation
  and its reason; a file that states nothing changes nothing, and a test
  compares the resolved policy across `tie`, `tii`, `tte` and `tec` key by key.
  - `tie.toml`'s `min_academic_age = 5` is gone: the key had been removed from
    the code and nothing read it.
  - `tec.toml` is added.
  - Tests that used the bare `load_policy()` as a neutral baseline now say
    `neutral(load_policy())` — the shipped policy is a real editorial stance,
    and borrowing it made those tests assert the stance rather than the
    mechanism under test.

- **The eligibility rule layer, rebuilt from first principles.** No
  compatibility kept: `eligibility.assess` takes a `CandidateRecord` and the
  policy exposes `constraint(<rule name>)` instead of a property per rule.
  - **One derivation per quantity** (`referee/record.py`). Career length was
    derived twice — `career_length` from the run's harvest, `unresponsive_veteran`
    from the person's publication profile — and on a live case the two
    disagreed for 158 of 197 candidates by as much as 28 years, in adjacent
    columns of the delivered spreadsheet. The one reading the harvest was the
    preference for early-career reviewers, so a 32-year veteran collected the
    early-career bonus because the search had only found his recent papers.
  - **`academic_age` and `career_length` become one `seniority` rule.** They
    were a floor and a ceiling on the same axis, and coincided whenever a
    doctorate year was stated. The basis — doctorate, else first publication —
    is now reported, because the two are different claims. The floor obeys the
    mode; the ceiling can never exclude anybody, enforced in the rule rather
    than trusted to the config, because a `require` ceiling once removed every
    senior researcher in a pool and left a run with nobody to invite.
  - **One registry.** All eight rules are in `eligibility.RULES` and run by one
    loop. Three used to be appended by `rank` *after* `Assessment.score` had
    been computed, so a `prefer` rule added there fed nothing; `score` is a
    property now, and abstentions are excluded from its denominator.
  - **Uniform abstention.** A rule with no evidence says so instead of printing
    as a pass, which two of them did.
  - **Facts are named `<rule>_<fact>`,** so the workbook groups columns by the
    rule that produced them rather than by a hand-kept prefix table that had
    already drifted. `*_known` and `*_gap` columns are gone — the VERIFY verdict
    and the threshold beside the value already carry them. 75 audit columns → 55.
  - Config: `[seniority]` takes `mode`/`min_years`/`max_years`;
    `min_academic_age`, `max_academic_age` and `[seniority.career]` are removed.

- **Reviewer discovery hands over one file.** `academia referee report` now writes
  `ongoing/<slug>/<slug>.xlsx` itself, beside the manuscript it is about, and
  that workbook is the whole deliverable. It is named after the case rather
  than after its contents because once it has been mailed on it has to say
  which submission it belongs to on its own. Everything in `5-shortlist/` —
  the two CSVs, the reading list, the dossiers — stays behind as working
  material for disputing a verdict.
  - `scripts/audit_xlsx.py` becomes `academia.referee.workbook`, and
    `openpyxl` moves from the optional `xlsx` extra into the dependencies: a
    run that cannot write a workbook has produced nothing to hand over. Rebuild
    one from a CSV already on disk with
    `python -m academia.referee.workbook <...>/contact-list-audit.csv`.
  - Writing over a workbook that is open in Excel now reports which file to
    close instead of an errno.

### Fixed

- **A candidate with no public address is no longer told not to invite them.**
  `invitation_readiness` rejected anybody without a verified address, so the
  workbook's headline column read "Do not invite" for people every rule had
  cleared — eight of ten invitable candidates on one live TTE case, purely
  because enrichment reaches only about a fifth of this field. It is now
  `check_first`, reason "no public address found — invite through the editorial
  system", which is what the contact list's own documentation already claimed
  and what the project's rule that a missing fact disqualifies nobody requires.
- **A conflict marked for review is no longer reported as a blocking reason.**
  The audit export collapsed `REVIEW` into `FILTERED`, so the workbook printed
  "Conflict of interest with the authors" in `Why not recommended` against
  candidates it simultaneously recommended checking — two of them on a live TTE
  case. A review-level conflict asks for a human; it excludes nobody. The
  column now carries all three states and only an excluding verdict names a
  reason.
- **Intake reads the editorial cover sheet properly.** Three defects, all found
  by re-verifying the workflow against live TTE proofs:
  - Two shipped regexes carried a literal backspace where a word boundary was
    meant, and matched nothing at all: the pattern that recognises an
    institution never recognised a university or a laboratory, and the one that
    closes the cover's author block never closed it. Between them an
    affiliation line and the `Additional information` heading became submitting
    authors. A test now refuses any control character in the module.
  - The title and keywords are read off the cover sheet when it has them. A
    proof whose IEEE template placeholder was never edited has no title of its
    own at all, and the manuscript's `Index Terms` sit against the
    introduction — one live run took its last two keywords from the first two
    sentences of it and searched for the wrong thing.
  - `pdf_text` falls back to the plainer reader whenever the layout reader
    fails, not only when it is missing. Installing the `pdf` extra could
    previously make a PDF unreadable that had been readable without it.

- **A query that could not be asked is no longer recorded as a query that found
  nothing.** Four defects, one shape — a failure reported as an empty result,
  which in a novelty search is the most expensive misreading available.

  - `run_probe` wrote `"status": "success"` as a literal that no data could
    contradict. `PaperSource.probe` returns a dead source as a *value*
    (`failure_reason="http_429"`) rather than raising, so the status has to be
    derived from the probe, not from having reached the next line; an exception
    path wrote the integer `0` into the same field. One vocabulary now
    (`success` / `failed` / `not_probed`), and every artifact carries the reason
    and the HTTP status.
  - An account-level failure (401/402/403/429) stops the run and records the
    remaining queries as `not_probed`, instead of repeating a wall once per
    query. `ACCOUNT_STATUSES` is a second question beside `TRANSIENT_STATUSES`:
    a 429 is worth retrying per page and is a wall per run, and reusing the
    first answer for the second is what made the misreading possible. `probe()`
    is deliberately still outside `with_retries`, with a comment saying why.
  - `failure_reasons()` reads the reason back out of the artifact, so it
    outlives the process that found it; the workflow no longer replaces it with
    "one or more queries failed (see audit log)" — a message pointing at a file
    that was written *empty* whenever every query failed.
  - The research brief's `[constraints]` reach the provider. They never did:
    the year range was read from the query dict alone, so every date bound in
    every brief was decoration, and nothing said so. Layering is now
    `query > queries.toml [constraints] > brief [constraints] > workspace.toml
    [defaults]`, and options a provider's signature does not name are dropped
    and **reported** rather than raising `TypeError` — which is what forwarding
    `content_types` did on three of five sources, booking the crash as a query
    failure that looked exactly like a query that matched nothing.
  - New workspaces default to `openalex` rather than a source whose search
    endpoint answers with front matter whatever it is asked.

  `run_probe`'s artifacts had no test coverage at all, which is how the
  mislabelling survived; `tests/read/test_probe_artifacts.py` and
  `test_query_kwargs.py` now pin the verdict, the reason, the HTTP status, the
  exit code and the abort.

### Added

- **Scopus as a source** (`sources/scopus.py`), for the two things no other
  source here states: journal articles and reviews counted per year, and the
  **author position** on each of them. `view=COMPLETE` returns the ordered
  author list with a 1-based `@seq`, so "first-author papers" is a count rather
  than an estimate. Registered in both factory tables and reachable as `scopus`
  or `elsevier`, but deliberately **not** in `SOURCE_NAMES`: it needs a key,
  answers from a weekly quota, and returns neither abstracts nor index terms, so
  a default multi-source run must not drift into it.

  Four properties of the API cost live debugging and are recorded in the module
  docstring, because each fails silently or misleadingly: `AUTHLAST()` is an
  author-search field and a 400 in a document search; two bare `AUTH()` terms
  ANDed together return *unrelated* documents rather than an intersection; a
  search finding one result returns an object where a list is expected, and one
  finding none returns a single entry carrying `error`; and the page size is 25
  because the service level rejects 100 and 200.

- **Corroborated profile matching** (`find_author_candidates`,
  `admit_candidate`). A name proposes candidate author ids; accepting one
  requires a document shared with someone the *record* names — a doctoral
  supervisor. A profile no corroboration supports is not returned, two supported
  equally are refused rather than ranked, and an uncorroborated profile enters at
  the `name_only` rung. A graduate whose only output is a conference paper is
  still that person and counts as zero journal articles: corroboration is tested
  on every document type, while the count is journal articles only.

- **`scopus_id` as an identity.** A column on `persons` with the usual partial
  unique index, a rung on the confidence ladder at 0.85 alongside
  `ieee_author_id`, and a place in `_find_person_id`'s precedence. Added through
  `db._ADDED_COLUMNS`, so an existing store gains the column rather than being
  rebuilt — `persons` holds facts a person paid to establish.

- **`profiles`, a sixth portable fact** — a person→profile mapping somebody
  confirmed, for the cases the evidence could not settle. Only the decided ones
  travel; a matched profile comes back by re-running the match. It rides the
  existing transport and identity gate, with one addition: a stated profile id
  now counts as identification, because the store that needs the correction is
  by definition the one whose search failed, and so may hold no person row and
  no ORCID to attach the fact to. The id is a persistent identifier and
  `person_id` is derived from it, so this cannot land a fact on a namesake.

- **`person_profiles`**, recording *who* stated a profile id and *where*, kept
  apart from `persons.scopus_id`, which records what the store resolved. That
  provenance is what makes a correction portable while a matched id is not.

- **`split_person_name`, `person_name_key` and `name_keys`** in `core/text.py`.
  The stores write "Zhu, Zi-Qiang", "ZHU Z.Q." and "Donoso Merlet, Felipe" for
  the same kinds of thing, and a key built from one spelling has to equal the key
  built from the others. `name_keys` returns a *set*: without a comma the word
  order is genuinely undecidable — "Geraint Jewell" and "Zhu Zi-Qiang" have one
  shape and opposite orders — so the honest answer is every reading, and two
  names match when their sets intersect.

- **`SCOPUS_API_KEY`** in `.env.template`, and a `scopus_api_key` line in
  `academia doctor` beside the OpenAlex and Semantic Scholar booleans.

- **Homepage-or-paper link** on the `decision` sheet and in `shortlist.csv`
  (`profile_url`): the candidate's ORCID record, else their publication
  profile, else the paper of theirs closest to this manuscript, whichever says
  most about the person. Clickable, and only ever a page that was observed —
  no constructed search, no university homepage guessed from a name. A
  plausible dead link in the only file the editor receives is worse than an
  empty cell.
- **Restricted countries** (`geo.restricted` in `configs/coi.toml`). A standing
  refusal to invite from named countries, separate from the cross-region
  preference: that one spreads a review across regions, this one is a sanctions
  regime or a publisher instruction. Read from the current affiliation, never
  from nationality or from a name. Off and empty by default, because refusing a
  whole country is a decision an editor makes explicitly; a switched-on rule
  with an empty list, or one naming something that is not a two-letter ISO code,
  is refused at load time rather than silently passing everybody. An unknown
  affiliation country is flagged for confirmation rather than guessed. TTE sets
  it to `["IN", "IR"]`.
- **Related-journal floor** (`activity.related_journals`). Requires that enough
  of the evidence which qualified a candidate be journal work rather than
  conference papers — a review report is a journal genre. Counted over the
  relevant evidence, so it asks whether somebody has published journal work on
  *this* topic, not how much they publish. Evidence now carries `venue` and
  `venue_type`; a paper whose venue type no source stated is reported rather
  than counted, and a candidate who would clear the floor if only those were
  resolved is sent to manual review instead of being failed. TTE requires 3.
- **Configurable reviewer eligibility** (`activity`, `seniority.doctoral`,
  `activity.invitations`, `activity.veteran` in `configs/coi.toml`). Prefers
  authors publishing inside a recent window, holds doctoral candidates to a
  year-of-study floor, and drops the long-career name that never answers an
  invitation. Each rule has its own `off`/`prefer`/`require` mode and its own
  window, so a journal moves one number rather than forking the pipeline.
  Missing evidence always passes, and that part is not configurable: an empty
  invitation history, an unresolved outcome or an unstated enrolment year is a
  gap in public data, not a fact about the person.
- **Per-year publication output** from OpenAlex (`counts_by_year`), stored in
  `person_output` and used by the activity and veteran rules. Reading activity
  off the harvested papers instead flagged 19 of 22 candidates on a live TTE run
  as dormant, Z. Q. Zhu among them, because the harvest only holds work on this
  manuscript's topic.
- **Sourced corrections in the `--homepages` hand-back**: `phd_start_year` /
  `phd_year` (+ `doctorate_source`) and `institution` / `institution_country`
  (+ `institution_source`). The doctoral-year floor could not be applied to
  anybody before this — ORCID states an enrolment year for a minority — and a
  verified current affiliation now outranks the bibliographic guess, which on a
  live run had Z. Q. Zhu at Beihang rather than Sheffield and scored his country
  accordingly.
- **`contact-list.csv`** — name, email, institution, nothing else, written by
  `report` beside the full shortlist. Blocked candidates are excluded from this
  export alone.
- **Portable facts (`academia referee facts`)** — the five things in the store nobody
  can re-derive (invitations, verified ranks, addresses, corrected affiliations,
  doctorate years) are exported as JSON Lines into a synced folder, one
  directory per device. Off unless `ACADEMIA_FACTS_SYNC=1`, and the location is
  always `ACADEMIA_FACTS_DIR` — nothing is copied anywhere by default, because
  these records are real people's addresses and employment. The database keeps
  to local disk regardless: WAL mode and a file-level syncer corrupt each other
  silently.
- **`academia referee invite`** — record an invitation and its outcome. Invitation
  history feeds the next manuscript's ranking and is the only evidence the two
  responsiveness rules have; until now nothing could write it.

- **reviewer-discovery** — candidate peer reviewers for a journal submission.
  Candidates are found as authors of demonstrably related work, never by asking a
  model for names. A deterministic rule engine decides conflicts of interest and
  cites the rule and evidence for each verdict. Geographic separation uses the
  candidate's current affiliation country; nothing is inferred from a name.
  Contact addresses are found on public pages with a recorded source, never
  generated from a pattern.
- **Accumulating store** — SQLite + FTS5 holding papers, people, institutions,
  career history, the co-author graph and invitation history. Each run makes the
  next one cheaper and better informed.
- **Source layer** — OpenAlex (primary for both papers and authors), IEEE Xplore,
  ORCID, Semantic Scholar, arXiv and DBLP behind a `PaperSource`/`AuthorSource`
  split.
- **literature-review** and **manuscript-review** migrated in, sharing the same
  library, the same PDF ingest and the same store.

- **`OPENALEX_API_KEY`, and the `.env` files that were documented but never
  read.** Anonymous OpenAlex access is metered at 1000 credits a day and a
  request costs 10, so about 100 requests — fewer than one multi-query review,
  after which every call answers 429. A key raises the daily limit to 10000
  credits (about 1000 requests). `_polite()` became `_identified()`, since it
  now carries a credential and not only the polite-pool contact, and the
  fixture recorder calls it rather than composing its own parameter set — a
  recorder that builds its own request is a fixture of a request the code no
  longer makes.

  The `.env` half is the part worth naming: the workspace README tells an
  operator where to put API keys, and **nothing on the search path read that
  file**. Only the Zotero and AI helpers loaded one, and they looked under the
  plugin root, which in an installed plugin holds no `.env` at all. So an
  operator could set a key in the documented place and be told by the API it was
  missing. Every console script now reads the applicable files at startup, from
  the one place all of them pass through, so a new script cannot forget to;
  `os.environ.setdefault` means the shell still wins. `academia doctor` reports
  whether the key is present.

### Changed

- `record_affiliation` no longer duplicates an undated affiliation. `year_from`
  is part of the primary key and SQLite treats every NULL as distinct, so
  `ON CONFLICT` never fired: with facts syncing on, 23 people became 458k rows.
- `_record_doctorate` no longer falls back to the current employer as the alma
  mater. A doctorate is rarely from where someone works now, and the fallback
  wrote "PhD, Beihang University" for a candidate whose only link to Beihang was
  a mis-parsed author index.
- `[scoring]` gains `activity = 0.07`, taken from `topic` (0.40 → 0.35) and
  `geographic` (0.10 → 0.08). Scores are not comparable with earlier shortlists;
  a journal that wants the old ranking sets `activity = 0.0` and keeps the gate.

- One HTTP and retry policy for every source, replacing four divergent copies.
- Record normalisation happens once, in `litreview.candidates`, rather than once
  per source.
- The 772-line pipeline orchestrator is dissolved into the modules that own each
  phase.
- Workspace location is a user setting (`ACADEMIA_DATA_ROOT`) rather than the
  result of walking up the tree looking for a project marker.

### Removed

- `acquire()` from the source interface — every implementation raised
  `NotImplementedError`; downloading is a transport concern.
- Backward compatibility with the pre-migration import paths, CLI flags and
  directory layout.

### Fixed

- A dead statement after `continue` in section extraction.
- `acquire_pdfs` imported from the wrong module in the acquire workflow.
- The Zotero MCP launcher resolving `.env` and `sys.path` as if it were a loose
  script rather than a console entry point.
- An off-by-one in the co-authorship window: `coauthor_years = 5` now means five
  years ending with the submission year, not six.

### CLI contract changes

New surface. `academia read` keeps its command names; every invocation now runs
through `uv run --project ${CLAUDE_PLUGIN_ROOT}`.

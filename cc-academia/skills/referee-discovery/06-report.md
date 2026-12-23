# 06 — Report

```bash
uv run --project "<plugin-root>" academia referee report --slug <slug> --top 25 --json
```

The shortlist distinguishes current institution from verified institutional
history. Historical employment and education are reported with dates and
sources, and the header summarises career-country exposure. A person may count
in several historical countries; this is career evidence, not nationality or
ethnicity, and it never overwrites the current-affiliation country.

## The deliverable

`ongoing/<slug>/<slug>.xlsx`, written beside `0-raw.pdf`. It is the only file
that leaves the workspace, which is why it is named after the case rather than
after its contents: mailed on, renamed by an inbox or dropped in a shared
folder, it still says which submission it belongs to.

Three sheets — `decision`, `audit`, `columns` — built from
`invitation-list-audit.csv` and documented in `academia/referee/workbook.py`,
then `reviewer list` (only after `import-scholarone`) and `works` (each
candidate's three closest works, plus the Locator's).

Beside the rule columns, the decision sheet states each candidate *as a
reviewer* (`academia/referee/reviewing.py`); none of it excludes or scores:

| Columns | Source |
|---------|--------|
| Found by (ours / locator / both); invitation on this manuscript | this run's evidence; the invitation record (`invite`, `import-scholarone`) |
| Public reviews, by journal, last 12 months, days since, reviewed for this journal | ORCID peer-review section |
| Articles in the window | OpenAlex yearly output |
| Our invitations in 12 months / still open | the invitation record, all manuscripts |
| Closest works | this run's evidence |
| Locator reviews, articles, workload, R-Score, works, WoS link | imported page only — no public source, never estimated |
| Review-record check | the above; thresholds in `[reviewing.record_check]` |

The review-record check reads *Check by hand* when a review count is out of
proportion to the person's output **and** only a free-mail address is known or
their affiliations span many countries. It is a hint for the editor and nothing
else. Anyone already invited on this manuscript reads *Already invited*, is left
off `invitation-list.csv`, and gets no blocking reason. The
`decision` sheet carries **Homepage or paper**: a clickable link to the ORCID
record, else the publication profile, else the paper of theirs closest to this
manuscript. Never a constructed search or a guessed university homepage — a
dead link in the one file the editor receives is worse than an empty cell.

## The working files

Everything below stays in the workspace. It exists so a verdict can be
disputed, and none of it is handed over.

The workflow exports exactly two CSV tables. `shortlist.csv` is comprehensive:
one row per candidate, scalar columns for sorting plus JSON cells for complete
one-to-many history. `invitation-list.csv` is deliberately minimal.

Writes into `5-shortlist/`:

- `shortlist.md` — the table to read
- `shortlist.csv` — the comprehensive table. It includes institutions,
  education, every address, publication evidence, COI findings, and invitation
  history in the corresponding `*_json` columns. `email` is the address that
  won on precedence and `email_alternate` is the other one surfaced directly.
  Read both before writing to anyone
  who has changed institution: a corresponding-author footnote outranks a staff
  page, and it necessarily predates the move, so the higher-ranked address is
  the likelier of the two to be dead.
- `invitation-list.csv` — name, email, institution and nothing else, for addressing
  the invitations. Blocked candidates are omitted from this one file: they stay
  in every other export so the editor can see they were considered, but a list
  whose only purpose is to send mail must not carry someone the conflict rules
  removed. A missing address reads `not found` rather than dropping the row.
- `reading-list.md` — the qualifying papers, to read before deciding
- `lookup-coverage.json` — missing, resolved, and never-searched public-data
  counts. A non-zero `never_searched` means reachability coverage is not final.
- `dossiers/` — one file per candidate, with the full audit trail

The domain signal is deliberately advisory. A mismatch can indicate an address
from before an institutional move, but it never reorders or discards an address;
the editor's existing choice to prefer published corresponding addresses is
preserved. `unknown` means there was no defensible institutional domain to
compare, not that the address is current.

## Ranking

The order is fixed and not tunable:

```
conflict status  >  expertise  >  geographic preference
```

Invitable candidates above the seniority ceiling follow all the other invitable
ones, in this same order (`[seniority] over_ceiling = "last"`; `"score"` lets the
ceiling cost score only).

Within `CLEAR`, the score is:

```
0.40 topic + 0.20 method + 0.15 recent expertise
+ 0.10 publication evidence + 0.08 geography
+ 0.07 activity        # the eligibility component
```

Every component appears in the dossier. A bare "91% suitable" is not something an
editor can act on or defend.

## Eligibility

Expertise says a candidate *could* review the manuscript. Eligibility says the
invitation is worth sending. **Six rules, and that is all of them** — the list
is closed, it lives in `eligibility.RULES`, and nothing outside that module may
add a ninth. Each is in `knowledge/common/policy/coi.toml` — **one set of rules for every IEEE
journal**, since they share a reviewer pool and an editorial policy. A venue's
`knowledge/venues/<slug>/policy/coi.toml` is where a journal records a deliberate deviation
and its reason, not a second copy of these numbers:

| Config table | Rule | Shipped | Fires when |
|--------------|------|---------|-----------|
| `geo.restricted` | `restricted_country` | require (IN, IR) | the current affiliation is in a country the journal will not invite from |
| `activity.related_journals` | `related_journals` | require (3; TEC 2) | too little of the relevant record is journal work |
| `activity.relevant` | `relevant_activity` | require | nothing on *this* topic in the last 3 years |
| `activity` | `recent_activity` | require | their publication profile shows no work at all in the last 3 years |
| `seniority.doctoral` | `doctoral_year` | require | a doctoral candidate before their 3rd year |
| `seniority` | `seniority` | prefer | outside the band — a floor, a preferred ceiling, or both. `min_years = 0`, `max_years = 10`: under ten years, no floor |

Every rule reads its quantities off one `CandidateRecord`, built once per
candidate. That is the point of it: `career_length` and `unresponsive_veteran`
used to derive career length separately, one from the run's harvest and one from
the person's profile, and on a live case they disagreed for 158 of 197
candidates by as much as 28 years — in adjacent columns of the same
spreadsheet. Worse, the one reading the harvest was the *preference for
early-career reviewers*, so a 32-year veteran collected the early-career bonus
because the search had only found his recent papers.

`seniority` is one axis with a floor and a ceiling, measured in years since the
doctorate where a doctorate year is stated and years since the first publication
otherwise; the basis is reported, because the two are different claims. **The
floor obeys the mode; the ceiling never excludes anybody**, whatever the mode
says. That is not a nicety — this journal's ceiling was once `require`, which
removed every senior researcher in the pool and left a run with nobody to
invite.

**Nothing reads whether an invitation was answered.** Two rules did — a
windowed response rate and an unresponsive-veteran gate — and both are gone
rather than switched off. They asked one question on two windows, so they agreed
by construction; on any store without a long invitation history both abstained;
and the veteran gate carried its *own* ten-year career threshold beside
`[seniority]`'s, so one axis had two numbers on it in two config tables. The
`reviewer_history` score component went with them, its 0.05 folded into `topic`.

Who was invited is still recorded, still travels between machines, and is still
reported beside a candidate in `shortlist.csv` and the dossier. It is simply not
something any rule or score judges. `academia referee invite` is now bookkeeping for the
editor rather than an input to the next run's ranking.

`[seniority]` therefore holds the only career threshold in the policy — a floor
and a preferred ceiling on one measured figure. The workbook heading states the
bounds **actually in force**: "at least 3 years", "under 10 years" or "between
3 and 10 years". It used to name the floor alone, so a journal whose whole
reason for setting the rule was a ten-year ceiling got a column headed with the
inherited default instead of the rule it had set.

The shipped policy sets no floor, because the case a floor guards against is
already a hard gate elsewhere: `[seniority.doctoral]` excludes a PhD student
before their third year outright, and a floor that can only cost score adds
nothing to that.

Each rule's audit columns are named after it — `seniority_years`,
`related_journals_count` — so the workbook groups them by the rule that produced
them instead of by a table of prefixes that goes stale. The *set* of columns is
derived from the rules that ran; what each is *called* is a table in
`referee/workbook_columns.py`, and tests run every rule over every branch to refuse a
column with no heading, no explanation, or a heading left behind by a deleted
rule.

Activity is read from the candidate's own OpenAlex output per year — their
whole record, not the papers this run harvested. The distinction is not
academic: measured against the harvested set, a live TTE run flagged 19 of 22
candidates as dormant, including Z. Q. Zhu, purely because their most recent
work is not on this manuscript's topic. When no profile is available the note
says `[harvested papers only]`, so a weaker basis is visible rather than
implied.

Each carries its own `mode`:

- `off` — not evaluated
- `prefer` — feeds the eligibility component and leaves its reason in the notes
- `require` — the candidate is excluded, and stays on the list with the reason

`require` excludes rather than penalising, for the same reason a conflict does:
blending a policy failure into a score is how somebody who does not meet the
policy climbs back onto the shortlist on expertise alone. Only `prefer` rules
feed the score, and they arrive in one column, `component_activity` — the
fraction of the *judged* `prefer` rules the candidate met. A rule that abstained
for want of evidence is not in the denominator: an abstention is the absence of
a measurement, not a met preference. It is `1.0` when nothing was judged, so an
all-`require` journal hands the same 0.07 to everyone left standing rather than
ranking them by it.

`activity` overlaps on purpose with `recent_expertise`, which reads the same
records from a different angle: that one asks how recent a candidate's
*qualifying* work is, this one asks whether they are still publishing at all. A
journal that considers that a double count sets `activity = 0.0` in `[scoring]`
and keeps the gate.

An excluded candidate keeps `coi_status = CLEAR` — **no detected conflict** —
but carries `blocked = True`, an empty score and the reason in `notes`. Blocked
rows sort below every invitable candidate whatever the reason, so the ranking
reads: invitable by conflict status, then expertise, then geography; then
everyone who was removed.

**Missing relevance evidence is not a pass.** A candidate with no relevant
paper in this run, even after `candidates` fetched and scored their own works,
reads *No evidence* on the relevance rules and is *Check first* at best.

**A missing fact never disqualifies anybody.** No publication years, no stated
enrolment year, **no public address** — each of these is
a gap in public data, not evidence about the person, and each passes. A
candidate with no address reads `check_first`, not `do_not_invite`: the
editorial system can address an invitation this tool cannot, and structured
sources reach only about a fifth of candidates in this field.

Windows, floors and thresholds are all keys in the config, and a journal file
overlays table by table — state only the keys you change:

```toml
[activity]
recent_years = 5

[seniority.doctoral]
mode = "off"
```

A rule set to `off` contributes no outcome and therefore no column, so a run
under a different policy produces a differently shaped file rather than a file
with columns of blanks that read like rules which found nothing wrong.

There is no separate `academic_age` rule any more. It was a floor in years
since the doctorate sitting beside a ceiling in years of publishing, and
whenever a doctorate year was known the two measured the same quantity from
different sources. One axis is one rule.

One thing is deliberately not configurable: a doctoral candidate whose enrolment
year is nowhere stated is always kept and marked. Turning that gap into an
exclusion would remove the people with the thinnest public records rather than
the ones who are too junior.

## Everything that is configurable

One file, `knowledge/common/policy/coi.toml`, overlaid table by table by the venue's
`knowledge/venues/<slug>/policy/coi.toml`, which a user file
`$ACADEMIA_CONFIG_DIR/journals/<slug>.toml` replaces when present. Nothing outside this is tunable, and nothing inside it
is stated twice.

| Table | What it sets |
|-------|--------------|
| `windows` | co-authorship years, dense-collaboration count, shared-doctorate overlap |
| `rules.block` / `rules.review` | which conflict relations exclude and which are flagged |
| `thresholds` | the heavy-citation count |
| `geo` | `mode` — prefer cross-region, hard filter, or off |
| `geo.restricted` | the countries a journal will not invite from |
| `identity` | `min_confidence` before an invitation goes out unasked |
| `seniority` | the one seniority axis: `mode`, `min_years`, `max_years` |
| `seniority.doctoral` | the doctoral year-of-study floor |
| `activity` | still-publishing window and minimum |
| `activity.relevant` | same window, asked of this manuscript's topic |
| `activity.related_journals` | the journal-work floor over the relevant record |
| `scoring` | the six component weights, including `geographic` |
| `retrieval` | pool size, fetch budgets, email precedence and confidence, `search_window_years` |
| `reviewing` | article window; `record_check` thresholds and free-mail domains |

Every eligibility table carries a `mode` of `off`, `prefer` or `require`, and
`off` removes the rule's columns from the audit rather than filling them with
blanks.

Deliberately **not** configurable, and each for a reason:

- **The ranking order.** Conflict status, then expertise, then geography. A
  journal that could reorder this could rank a conflicted reviewer first.
- **The seniority ceiling's power to exclude.** It can cost score and
  position in the list, never the invitation.
- **A doctoral candidate with no stated enrolment year.** Always kept and
  marked; turning that gap into an exclusion would remove the people with the
  thinnest public records rather than the ones who are too junior.
- **A missing fact.** No publication years, no doctorate year, no invitation
  history, no address: each abstains. There is no switch that makes an absence
  into evidence.
- **The recency decay** on `recent_expertise`: ten years, linear. It shapes a
  component rather than gating anybody, and the knob that matters is that
  component's own weight in `scoring`.

## Geography

Cross-region candidates score higher by default: the submission's origin
country against the candidate's **current affiliation country**. How much
higher is `scoring.geographic`, like every other component — there is no second
key for it. Nothing is
inferred from a name — a Chinese researcher now at Stanford counts as US, which
is both more accurate and avoids profiling reviewers by ethnicity.

An unknown country is neutral, never penalised.

A journal that genuinely requires exclusion rather than preference sets
`geo.mode = "hard_filter"` in its config.

## Presenting it

Hand over the workbook itself (`ongoing/<slug>/<slug>.xlsx`); everything in `5-shortlist/` is working material,
kept so a verdict can be disputed, not sent to anybody. Do not paste a shortlist table into the conversation as a
substitute: the workbook states the rule behind every column and a pasted table does not. Walk the user through
the top handful. For each:

- who they are and where
- the two or three papers that make them a fit
- the conflict status in words, with the rule when it is not `CLEAR`
- whether an address was found, and from where

Then flag what needs their judgement:

- `REVIEW` candidates — what the flag is, and whether it matters in this case
- low identity confidence — confirm before inviting
- an unusually thin shortlist — nearly always a query problem, so offer to go
  back to step 01 rather than quietly lowering the bar

What the shortlist means:

- **Clear\*** is *no detected conflict*. Never report it as "no conflict": a
  bibliographic database cannot prove the absence of a personal, financial or
  competitive relationship. Say so if the user reads it as a guarantee.
- **Blocked candidates stay on the list.** An editor needs to see that an obvious
  name was considered and why it was set aside.
- **A score is never the whole answer.** Every row carries its evidence, and each
  dossier breaks the score into components.
- **Email `not found` means not found.** No address is ever generated from a
  name-and-domain pattern; a guess either bounces or reaches the wrong person.

## Afterwards

Once invitations go out, record them — one command per candidate:

```bash
uv run --project "<plugin-root>" academia referee invite --slug <slug> --person <person_id> --invited-at 2026-03-01 --responded yes --accepted no --note "thorough, on time"
```

When the editor can save the manuscript's ScholarOne *Assign Reviewers* page,
`academia referee import-scholarone` records every invitation on it at once, with its
status — see `04-enrich.md`.

Leave `--responded` unset while the outcome is still open. Run the command again
for the same person when the answer arrives: it amends that invitation rather
than adding a second one.

**This is bookkeeping, not an input.** No rule and no score reads whether an
invitation was answered — the two rules that did were removed, because they
asked one question on two windows and abstained for everybody on any store
without a long history. What the record buys you is knowing who you have
already asked, on this submission and every earlier one; it is one of the few
facts nobody can re-derive, so it travels between machines. It is reported
beside a candidate in `shortlist.csv` and in their dossier.

Offer this; do not do it unasked.

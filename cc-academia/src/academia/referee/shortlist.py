"""One shortlist row per ranked candidate, and the links and signals read off it."""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass, field
from typing import Any

from academia.referee import reviewing, trajectory
from academia.referee.coi import CLEAR
from academia.referee.emails import EmailFinding
from academia.referee.rank import Candidate


@dataclass
class Row:
    rank: int
    candidate: Candidate
    email: EmailFinding
    #: The best address that is not the one offered first. A candidate who has
    #: changed institution has two, and which one reaches them is the editor's
    #: call rather than the precedence table's.
    alternate: EmailFinding = field(default_factory=EmailFinding)
    #: The reviewing columns (``reviewing.signals``), keyed by column name.
    signals: dict[str, Any] = field(default_factory=dict)

    @property
    def already_invited(self) -> bool:
        """Invited on *this* manuscript, in any state — so not a new proposal."""
        return self.signals.get("invitation_status", reviewing.NOT_INVITED) != reviewing.NOT_INVITED

    @property
    def has_locator(self) -> bool:
        return self.signals.get("found_by") in ("locator", "both")

    @property
    def position(self) -> str:
        """Academic rank, as stated by a source. Never inferred from output."""
        from academia.core.seniority import UNKNOWN, label

        person = self.candidate.person
        if person.rank != UNKNOWN:
            return label(person.rank)
        # A title nobody could classify still tells the editor more than
        # "unknown", which should mean nobody stated anything at all.
        return person.stated_title or label(UNKNOWN)

    @property
    def institution(self) -> str:
        affiliation = self.candidate.person.current_affiliation
        return affiliation.institution if affiliation else "unknown"

    @property
    def country(self) -> str:
        return self.candidate.person.country_code or "unknown"

    @property
    def score_text(self) -> str:
        return "blocked" if self.candidate.blocked else f"{self.candidate.score:.2f}"

    @property
    def dossier_name(self) -> str:
        return f"{self.rank:02d}-{self.candidate.person.person_id}.md"

    @property
    def evidence_text(self) -> str:
        count = len(self.candidate.evidence)
        if not count:
            return "none"
        years = [e.year for e in self.candidate.evidence if e.year]
        span = f"{min(years)}–{max(years)}" if years else "undated"
        # Linked, because the papers are what an editor judges a candidate on
        # and the dossier is where they are listed with their own links.
        return f"[{count} related papers ({span})](dossiers/{self.dossier_name})"

    @property
    def coi_text(self) -> str:
        verdict = self.candidate.verdict
        if verdict is None or verdict.status == CLEAR:
            return "Clear*"
        return f"{verdict.status}: {verdict.summary()}"

    @property
    def email_text(self) -> str:
        return self.email.email if self.email.found else "not found"

    def as_list(self) -> list[str]:
        return [
            str(self.rank),
            self.candidate.person.display_name,
            self.position,
            self.institution,
            self.country,
            trajectory.history_text(self.candidate.person),
            self.score_text,
            self.evidence_text,
            self.coi_text,
            self.email_text,
        ]


def build_rows(
    candidates: list[Candidate],
    emails: dict[str, EmailFinding] | None = None,
    alternates: dict[str, EmailFinding] | None = None,
    signals: dict[str, dict[str, Any]] | None = None,
) -> list[Row]:
    lookup = emails or {}
    second = alternates or {}
    stated = signals or {}
    return [
        Row(
            rank=index,
            candidate=candidate,
            email=lookup.get(candidate.person.person_id, EmailFinding()),
            alternate=second.get(candidate.person.person_id, EmailFinding()),
            signals=stated.get(candidate.person.person_id, {}),
        )
        for index, candidate in enumerate(candidates, start=1)
    ]


_NON_INSTITUTION_HOSTS = {
    "api.openalex.org",
    "openalex.org",
    "orcid.org",
    "ror.org",
    "doi.org",
    "dx.doi.org",
}


def email_affiliation_domain(person, email: str) -> str:
    """Conservative recency signal; it never changes address precedence."""
    affiliation = person.current_affiliation
    domain = (email or "").lower().partition("@")[2]
    if not affiliation or not domain or not affiliation.source_url:
        return "unknown"
    host = urllib.parse.urlparse(affiliation.source_url).netloc.lower().split(":")[0]
    host = host.removeprefix("www.")
    if not host or host in _NON_INSTITUTION_HOSTS:
        return "unknown"
    if host == domain or host.endswith("." + domain) or domain.endswith("." + host):
        return "match"
    return "mismatch"


def profile_url(candidate: Candidate) -> str:
    """One link that answers "who is this person?", or nothing.

    An IEEE Xplore author page comes first where we have one. For an IEEE
    submission it is the page the editor already has open, it lists the person's
    work in the venue being reviewed, and it is the only one of these that the
    publisher maintains — so it stays right when an ORCID record goes stale.
    ORCID follows: employment and education, and the one identifier that
    resolves a name with certainty. Then the publication profile, then a single
    paper, which carries neither but does at least show the work that qualified
    them here. The paper chosen is the closest to the manuscript, which is the
    one an editor would read first anyway.

    Every candidate is a URL that already exists. Nothing here constructs a
    search, guesses a university homepage from a name, or links a page that has
    not been observed — a plausible-looking dead link in the only file the
    editor receives is worse than an empty cell. The Xplore author id is one
    IEEE stated for this person, so the page it names is one they have.
    """
    person = candidate.person
    if person.ieee_author_id:
        return f"https://ieeexplore.ieee.org/author/{person.ieee_author_id}"
    if person.orcid:
        return f"https://orcid.org/{person.orcid}"
    if person.openalex_id:
        return f"https://openalex.org/{person.openalex_id}"
    best = max(candidate.evidence, key=lambda item: item.similarity, default=None)
    if best is None:
        return ""
    if best.url:
        return best.url
    return f"https://doi.org/{best.doi}" if best.doi else ""

"""Email facts: trusted sources, extraction from text, and matching to a person.

Email rules, in order of trust:

1. a corresponding-author address printed in a published paper
2. an official institutional profile page
3. an official lab or group page
4. an ORCID record where the researcher chose to publish their address

There is no fifth rule. ``firstname.lastname@example.edu`` is never generated:
a guessed address either bounces or reaches the wrong person, and an editor
cannot tell which. When nothing is found the answer is ``not_found``.
"""

from __future__ import annotations

import html
import re
import sqlite3
from dataclasses import dataclass
from typing import Any

from academia.core import log
from academia.core.models import Person
from academia.store import person_store

EMAIL_SOURCES = (
    "published_corresponding",
    "published_author",
    "institutional_profile",
    "lab_homepage",
    "orcid_public",
)

EMAIL_CONFIDENCE = {
    "published_corresponding": 0.95,
    "published_author": 0.85,
    "institutional_profile": 0.9,
    "lab_homepage": 0.75,
    "orcid_public": 0.7,
}

NOT_FOUND = "not_found"

#: Weakest first. An address on the researcher's own institutional profile is
#: the one they maintain; the ORCID field is frequently years out of date.
EMAIL_PRECEDENCE = (
    "orcid_public",
    "lab_homepage",
    "published_author",
    "institutional_profile",
    "published_corresponding",
)

_ORCID_RECORD_URL = "https://orcid.org/{orcid}"
_ORCID_URL_PATTERN = re.compile(
    r"^https?://(?:www\.)?orcid\.org/(\d{4}-\d{4}-\d{4}-[\dX]{4})/?$", re.I
)

_EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_GROUPED_EMAIL_PATTERN = re.compile(r"\{([^{}]+)\}\s*@\s*([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
_EMAIL_LOCAL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+$")
_CLOUDFLARE_EMAIL = re.compile(r"data-cfemail=[\"']([0-9a-f]{4,})[\"']", re.IGNORECASE)

#: Addresses that belong to a service rather than a person.
_ROLE_PREFIXES = (
    "info@",
    "contact@",
    "admin@",
    "support@",
    "webmaster@",
    "enquiries@",
    "office@",
    "noreply@",
    "no-reply@",
)


@dataclass
class EmailFinding:
    email: str = ""
    source: str = NOT_FOUND
    source_url: str = ""
    confidence: float = 0.0

    @property
    def found(self) -> bool:
        return bool(self.email)

    def as_dict(self) -> dict[str, Any]:
        return {
            "email": self.email or None,
            "source": self.source,
            "source_url": self.source_url or None,
            "confidence": self.confidence,
        }


def extract_emails(text: str) -> list[str]:
    """Pull plausible personal addresses out of a page, dropping role accounts."""
    raw = text or ""
    cloudflare = []
    for encoded in _CLOUDFLARE_EMAIL.findall(raw):
        try:
            key = int(encoded[:2], 16)
            cloudflare.append(
                "".join(
                    chr(int(encoded[index : index + 2], 16) ^ key)
                    for index in range(2, len(encoded), 2)
                )
            )
        except ValueError:
            continue
    source = html.unescape(raw).replace("\uff20", "@").replace("\uff0e", ".")
    # Institutional CMSs sometimes wrap each visual fragment in its own span
    # or insert an HTML comment inside the address. The rendered text is still
    # public, so scan that representation as well as the source markup.
    rendered = visible_text(source)

    def normalize(value: str) -> str:
        value = re.sub(r"\s*[\[(]\s*at\s*[\])]\s*", "@", value, flags=re.IGNORECASE)
        value = re.sub(r"\s*[\[(]\s*dot\s*[\])]\s*", ".", value, flags=re.IGNORECASE)
        value = re.sub(r"(?<=[A-Za-z0-9._%+-])\s*@\s*(?=[A-Za-z0-9])", "@", value)
        return re.sub(r"(?<=[A-Za-z0-9])[ \t]*\.[ \t]*(?=[A-Za-z]{2,}\b)", ".", value)

    source = normalize(source)
    rendered = normalize(rendered)
    matches = [*_EMAIL_PATTERN.findall(source), *_EMAIL_PATTERN.findall(rendered), *cloudflare]
    for local_parts, domain in _GROUPED_EMAIL_PATTERN.findall(source):
        matches.extend(
            f"{local.strip()}@{domain}"
            for local in re.split(r"[,;]", local_parts)
            if _EMAIL_LOCAL_PATTERN.fullmatch(local.strip())
        )
    found = []
    for match in matches:
        lowered = match.lower()
        if lowered.startswith(_ROLE_PREFIXES):
            continue
        if lowered.endswith((".png", ".jpg", ".gif")):
            continue
        found.append(lowered)
    return list(dict.fromkeys(found))


def visible_text(text: str) -> str:
    """Return what a person sees, without HTML attributes inflating distance."""
    source = html.unescape(text or "")
    # Block boundaries separate visible fields; inline spans may split a single
    # address and must remain joined.
    source = re.sub(
        r"</?(?:div|p|h[1-6]|li|tr|td|th|section|article|br|hr)\b[^>]*>",
        "\n",
        source,
        flags=re.IGNORECASE,
    )
    without_markup = re.sub(r"<[^>]*>", "", source)
    return "\n".join(" ".join(line.split()) for line in without_markup.splitlines()).strip()


def _name_parts(name: str) -> list[str]:
    """Unicode letter-only name parts, without citation punctuation."""
    return [part.lower() for part in re.findall(r"[^\W\d_]+", name or "") if len(part) > 1]


def _name_tokens(person: Person) -> list[str]:
    tokens = [part for name in [person.display_name, *person.names] for part in _name_parts(name)]
    return list(dict.fromkeys(tokens))


#: At most this many letters may form initials; an optional numeric account
#: suffix does not count toward the limit.
MAX_INITIALS_LOCAL = 4


def _initials_strength(local: str, person: Person) -> int:
    """Whether a local part carries only this person's initials and optional digits.

    ``gww`` is Geng Wei Wei and ``ys`` is Yilmaz Sozer: the address carries the
    name, but not as a substring, so the token test above cannot see it. A
    Chinese given name is written as one token ("Weiwei") while its address
    spells out both syllables, which is why this compares *sets* of letters
    rather than a fixed initial order.

    It is deliberately unforgiving. Every one of the person's initials must
    appear and no other letter may, so "gg" is not Weiwei Geng and neither is
    "gwx". Even then the result is only weak: two colleagues in one department
    share initials as readily as they share a surname, so the caller's
    sole-match rule still decides whether the address is used.
    """
    match = re.fullmatch(rf"([a-z]{{2,{MAX_INITIALS_LOCAL}}})\d*", local)
    if match is None:
        return 0
    local = match.group(1)
    for name in [person.display_name, *person.names]:
        parts = _name_parts(name)
        initials = {part[0] for part in parts}
        if len(initials) > 1 and set(local) == initials:
            return 1
    return 0


def match_strength(email: str, person: Person) -> int:
    """How confidently an address belongs to this person: 0 none, 1 weak, 2 strong.

    Strong means the local part carries more than a surname — either two name
    parts ("anna.berg"), or an initial followed by the surname ("aberg"), which
    is the ordinary academic form. Weak means a bare surname, which on a
    department directory is shared by everyone in a large family of namesakes,
    or a local part that is purely the person's initials ("gww", "ys"), which
    collides just as easily.
    """
    local = (email or "").split("@", 1)[0].lower()
    tokens = _name_tokens(person)
    if not tokens or not local:
        return 0
    hits = [token for token in tokens if token in local]
    if not hits:
        return _initials_strength(local, person)
    if len(hits) >= 2:
        return 2
    hit = hits[0]
    position = local.index(hit)
    prefix = local[:position]
    others = [t for t in tokens if t != hit]
    display_parts = _name_parts(person.display_name)
    surname = display_parts[-1] if display_parts else ""
    if hit == surname and any(other[0] in prefix for other in others):
        return 2
    # A weak match means surname only, not any single name fragment. Given-name
    # fragments can occur accidentally inside another person's local part
    # (e.g. ``hua`` in ``rundhuang``).
    return 1 if hit == surname else _initials_strength(local, person)


def match_email_to_person(emails: list[str], person: Person, *, allow_weak: bool = True) -> str:
    """Pick the address most likely to belong to this person.

    Requires the local part to carry a piece of their name. Without that check a
    departmental page yields whichever address appeared first, which is how
    invitations reach the wrong researcher.

    A *weak* match — the surname alone — is only accepted when it is the sole
    match on the page. On someone's own profile there is nobody else it could
    belong to; on a faculty directory listing three Lius, it is a coin toss, and
    a wrong address is worse than none.
    """
    scored = [(match_strength(email, person), email) for email in emails]
    strong = [email for strength, email in scored if strength == 2]
    if strong:
        return strong[0]
    weak = [email for strength, email in scored if strength == 1]
    if not allow_weak:
        return ""
    if len(weak) == 1:
        return weak[0]
    if weak:
        log.detail(
            f"{person.display_name}: {len(weak)} addresses match the surname alone; none attributed"
        )
    return ""


def match_email_in_text(text: str, person: Person, *, radius: int = 240) -> str:
    """Attribute an address printed beside the author's full name.

    Conference headers often use opaque usernames (``mlj`` or an employee ID),
    so the local part cannot identify the author.  Proximity can, but only when
    exactly one address occurs close to an exact full-name occurrence.
    """
    emails = extract_emails(text)
    direct = match_email_to_person(emails, person)
    if direct:
        return direct
    lowered_versions = [text.casefold()]
    rendered = visible_text(text).casefold()
    if rendered != lowered_versions[0]:
        lowered_versions.append(rendered)
    names = [person.display_name, *person.names]
    nearby: list[str] = []
    for name in names:
        clean = " ".join(name.casefold().split())
        if len(clean.split()) < 2:
            continue
        for lowered in lowered_versions:
            start = 0
            while (position := lowered.find(clean, start)) >= 0:
                window = lowered[max(0, position - radius) : position + len(clean) + radius]
                nearby.extend(email for email in emails if email.casefold() in window)
                start = position + len(clean)
    unique = list(dict.fromkeys(nearby))
    return unique[0] if len(unique) == 1 else ""


def _stored_finding(row: sqlite3.Row) -> EmailFinding:
    return EmailFinding(
        email=row["email"],
        source=row["source"],
        source_url=row["source_url"] or "",
        confidence=row["confidence"],
    )


def report_emails(
    conn: sqlite3.Connection, person_ids: list[str], audit: dict[str, dict]
) -> tuple[dict[str, EmailFinding], dict[str, EmailFinding]]:
    """The address a report shows per person, and the best other address observed.

    The audit snapshot (``enrichment.jsonl`` rows by person) comes first; the
    database is the durable source of verified addresses, and fills every person
    the snapshot lacks, since the snapshot can be partial after an interrupted or
    targeted pass and must not make verified contacts disappear from a report.
    The alternate is the best stored address other than the chosen one.
    """
    emails = {
        pid: EmailFinding(
            email=(row["email"] or {}).get("email") or "",
            source=(row["email"] or {}).get("source") or NOT_FOUND,
            source_url=(row["email"] or {}).get("source_url") or "",
            confidence=(row["email"] or {}).get("confidence") or 0.0,
        )
        for pid, row in audit.items()
    }
    alternates: dict[str, EmailFinding] = {}
    for pid in person_ids:
        stored = person_store.emails_of(conn, pid)
        if not emails.get(pid, EmailFinding()).email and stored:
            emails[pid] = _stored_finding(stored[0])
        chosen = emails.get(pid, EmailFinding()).email
        if other := next((row for row in stored if row["email"] != chosen), None):
            alternates[pid] = _stored_finding(other)
    return emails, alternates

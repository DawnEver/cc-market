"""Discover a candidate's public address by reading pages they published.

Pages come through ``PageFetcher`` (rate-limited, size-capped, circuit-broken
per host); what counts as an address and whose it is lives in
``academia.referee.emails``.
"""

from __future__ import annotations

import re
import sqlite3
import time
import urllib.parse

from academia.core import http, log
from academia.core.models import Person
from academia.referee.emails import (
    EMAIL_CONFIDENCE,
    EMAIL_PRECEDENCE,
    EmailFinding,
    extract_emails,
    match_email_in_text,
    match_email_to_person,
)
from academia.sources.orcid import Contact, Orcid
from academia.store import person_store

_ORCID_RECORD_URL = "https://orcid.org/{orcid}"
_ORCID_URL_PATTERN = re.compile(
    r"^https?://(?:www\.)?orcid\.org/(\d{4}-\d{4}-\d{4}-[\dX]{4})/?$", re.I
)


#: Public homepages are small. Anything larger is a document dump or a listing
#: page, and reading further costs time without adding contact details.
MAX_PAGE_BYTES = 1_000_000

#: Consecutive failures tolerated per host before it is left alone. The design
#: circuit-breaks rather than retrying: a dead or blocking host must cost one
#: run a few seconds, not a few minutes.
HOST_FAILURE_BUDGET = 2

#: Leading pages of a fetched PDF that are read; the last page (author
#: biographies) is always read too. 0 reads the whole paper. The policy key
#: ``retrieval.pdf_front_pages`` overrides it.
PDF_FRONT_PAGES = 30

#: Seconds between requests. One page per researcher, so politeness costs little.
PAGE_REQUEST_DELAY = 1.0

#: Hosts that only ever redirect. Counting failures against them would let two
#: dead publishers disable every remaining lookup, since almost every
#: open-access landing page is a doi.org link.
REDIRECTORS = frozenset({"doi.org", "dx.doi.org", "www.doi.org"})


class PageFetcher:
    """Rate-limited, size-capped page reader with a per-host circuit breaker.

    Injected into email discovery rather than called from it, so the crawl
    policy stays a decision of the caller and the discovery logic stays
    testable without a network.
    """

    def __init__(
        self,
        *,
        getter=None,
        delay: float = PAGE_REQUEST_DELAY,
        max_bytes: int = MAX_PAGE_BYTES,
        failure_budget: int = HOST_FAILURE_BUDGET,
        timeout: int = 15,
        pdf_front_pages: int = PDF_FRONT_PAGES,
        fallback_getter=None,
        rescue_getter=None,
    ) -> None:
        self._getter = getter or http.get_body_resolved
        self._delay = delay
        self._max_bytes = max_bytes
        self._failure_budget = failure_budget
        self._timeout = timeout
        self._pdf_front_pages = pdf_front_pages
        self._fallback_getter = fallback_getter
        self._rescue_getter = (
            rescue_getter
            if rescue_getter is not None
            else (http.get_body_via_curl if getter is None else None)
        )
        self._failures: dict[str, int] = {}
        self._last_request = 0.0

    def _host(self, url: str) -> str:
        return urllib.parse.urlparse(url).netloc.lower()

    def _as_text(self, result, url: str) -> tuple[str, str]:
        return _page_fetcher_as_text(result, url, pdf_front_pages=self._pdf_front_pages)

    def __call__(self, url: str) -> str:
        """Return the page text, or an empty string. Never raises."""
        host = self._host(url)
        if host not in REDIRECTORS and self._failures.get(host, 0) >= self._failure_budget:
            log.detail(f"skipping {host}: past its failure budget for this run")
            return ""

        elapsed = time.monotonic() - self._last_request
        if self._delay and elapsed < self._delay:
            time.sleep(self._delay - elapsed)
        self._last_request = time.monotonic()

        try:
            result = self._getter(url, "homepage", timeout=self._timeout)
        except Exception as error:
            for fallback in (self._rescue_getter, self._fallback_getter):
                if fallback is None:
                    continue
                try:
                    result = (
                        fallback(url, "homepage", timeout=self._timeout)
                        if fallback is self._rescue_getter
                        else fallback(url)
                    )
                except Exception:  # noqa: S112 -- fallback chain: a fetcher that fails hands the URL to the next fallback
                    continue
                else:
                    text, final_url = self._as_text(result, url)
                    return (text or "")[: self._max_bytes]
            # A request that never reached a publisher cannot be held against
            # one, and holding it against the redirector every landing page
            # shares would disable the rest of the run after two dead links.
            if host not in REDIRECTORS:
                self._failures[host] = self._failures.get(host, 0) + 1
            log.detail(f"could not read {url}: {error}")
            return ""

        text, final_url = self._as_text(result, url)
        final_host = self._host(final_url)
        if final_host and final_host not in REDIRECTORS:
            self._failures.setdefault(final_host, 0)
        return (text or "")[: self._max_bytes]


def _page_fetcher_as_text(
    result, url: str, *, pdf_front_pages: int = PDF_FRONT_PAGES
) -> tuple[str, str]:
    """Normalise a getter's return value to ``(text, final_url)``.

    Bytes are the real fetch: an address printed only in a paper's PDF is
    unreachable if the body was decoded as UTF-8 on the way in. A test may still
    inject a plain string, and a two-tuple of text is what the older getter
    returned, so both keep working.
    """
    from academia.referee.paper_addresses import looks_like_pdf, pdf_text

    if isinstance(result, tuple) and len(result) == 3:
        body, content_type, final = result
        if isinstance(body, bytes):
            if looks_like_pdf(body, content_type, final):
                return pdf_text(body, front_pages=pdf_front_pages), final
            return body.decode("utf-8", errors="replace"), final
        return body or "", final
    if isinstance(result, tuple):
        text, final = result
        return text or "", final
    return result or "", url


def email_source_for(url: str, email: str = "") -> str:
    """Institutional profile, or a lab page.

    A university is not always spelled out in its domain — mcmaster.ca and
    uwindsor.ca are as institutional as any .edu. When the address sits on the
    same domain as the page that published it, the page belongs to the employer.
    """
    if _looks_institutional(url):
        return "institutional_profile"
    domain = (email or "").partition("@")[2].lower()
    host = urllib.parse.urlparse(url or "").netloc.lower()
    if domain and (host == domain or host.endswith("." + domain)):
        return "institutional_profile"
    return "lab_homepage"


def discover_email(
    conn: sqlite3.Connection,
    person: Person,
    *,
    contact: Contact | None = None,
    fetcher=None,
    extra_urls: list[str] | None = None,
    seen_pages: dict[str, list[str]] | None = None,
    max_papers_per_candidate: int = 4,
    email_confidence: dict[str, float] | None = None,
    email_precedence: tuple[str, ...] | None = None,
    orcid: Orcid | None = None,
) -> EmailFinding:
    """Find a public professional address, in the order the policy requires.

    Precedence is published corresponding address, then an institutional page,
    then a lab page, then a public ORCID address — deliberately not cheapest
    first. An address on the researcher's own institutional profile is the one
    they maintain; the ORCID field is often years stale.

    Every page read is one the researcher published themselves in their ORCID
    record, or one the editor supplied. Nothing here searches the open web for
    a person, and nothing constructs an address from a name and a domain.
    """
    contact = contact or Contact()
    # A verified lookup may establish the ORCID before identity enrichment did.
    # Read its public contact endpoint instead of scraping the JavaScript page.
    for url in extra_urls or []:
        match = _ORCID_URL_PATTERN.match(url.strip())
        if not match:
            continue
        verified = (orcid or Orcid()).get_contact(match.group(1))
        contact = Contact(
            emails=list(dict.fromkeys([*contact.emails, *verified.emails])),
            urls=list(dict.fromkeys([*contact.urls, *verified.urls])),
        )
    confidence = email_confidence or EMAIL_CONFIDENCE
    precedence = email_precedence or EMAIL_PRECEDENCE
    source_rank = {source: rank for rank, source in enumerate(precedence)}
    candidates: list[EmailFinding] = []

    # What is already stored competes, it does not win by default. Handing back
    # a better URL is the documented way to correct an address, and returning
    # here made that impossible: the correction was fetched and matched, and
    # then thrown away because the answer had already been given.
    for row in person_store.emails_of(conn, person.person_id):
        if row["source"] in confidence:
            candidates.append(
                EmailFinding(
                    email=row["email"],
                    source=row["source"],
                    source_url=row["source_url"] or "",
                    confidence=row["confidence"],
                )
            )

    urls = [*(extra_urls or []), *contact.urls]

    # Looking again is worth minutes of fetching when it can change the answer,
    # and nothing when it cannot. It can when the editor handed back a URL, or
    # when there is no address yet; with an address already stored and no new
    # page to read, the crawl would only rediscover what is above.
    if candidates and not urls:
        return max(candidates, key=lambda finding: source_rank.get(finding.source, -1))

    for address in contact.emails:
        candidates.append(
            EmailFinding(
                email=address,
                source="orcid_public",
                source_url=_ORCID_RECORD_URL.format(orcid=person.orcid) if person.orcid else "",
                confidence=confidence["orcid_public"],
            )
        )

    # Explicit profile/lab URLs are cheap and intentional. Try them before the
    # publication fallback so a batch of verified pages does not also trigger
    # hundreds of publisher and PDF requests.
    if fetcher is not None:
        for url in urls:
            text = fetcher(url)
            if not text:
                continue
            match = match_email_in_text(text, person)
            if not match:
                continue
            source = email_source_for(url, match)
            candidates.append(
                EmailFinding(
                    email=match,
                    source=source,
                    source_url=url,
                    confidence=confidence[source],
                )
            )

    # Publication crawling is the expensive fallback. Once an address is
    # stored, only explicitly supplied pages can improve/correct it; re-reading
    # up to N papers for that person adds minutes to a batch lookup without
    # changing the evidence the editor just supplied.
    if fetcher is not None and not candidates:
        from academia.referee.paper_addresses import email_from_publications

        published = email_from_publications(
            conn,
            person,
            fetcher=fetcher,
            seen_pages=seen_pages,
            max_papers=max_papers_per_candidate,
            confidence=confidence["published_corresponding"],
            author_confidence=confidence["published_author"],
        )
        if published.found:
            candidates.append(published)

    if not candidates:
        return EmailFinding()

    best = max(candidates, key=lambda finding: source_rank.get(finding.source, -1))

    # Every address that was actually observed is kept, not only the one that
    # won on precedence. Someone who has moved institution has a footnote
    # address and a current staff-page address, both real, and which of them
    # reaches them is a judgement the editor makes at the point of writing.
    for finding in candidates:
        person_store.record_email(
            conn,
            person.person_id,
            finding.email,
            source=finding.source,
            source_url=finding.source_url,
            confidence=finding.confidence,
        )
    return best


def find_email(
    conn: sqlite3.Connection,
    person: Person,
    *,
    page_fetcher=None,
    homepage_urls: list[str] | None = None,
) -> EmailFinding:
    """Look for a public professional address, recording where it came from.

    ``page_fetcher`` is injected so this is testable and so a caller can decide
    the crawl policy. Without one, only addresses already in the database are
    considered — the function never invents a pattern to fill the gap.
    """
    stored = person_store.emails_of(conn, person.person_id)
    if stored:
        row = stored[0]
        return EmailFinding(
            email=row["email"],
            source=row["source"],
            source_url=row["source_url"] or "",
            confidence=row["confidence"],
        )

    if page_fetcher is None or not homepage_urls:
        return EmailFinding()

    for url in homepage_urls:
        try:
            text = page_fetcher(url)
        except Exception as error:
            log.detail(f"skipped {url}: {error}")
            continue
        candidate = match_email_to_person(extract_emails(text), person)
        if not candidate:
            continue
        source = "institutional_profile" if _looks_institutional(url) else "lab_homepage"
        finding = EmailFinding(
            email=candidate,
            source=source,
            source_url=url,
            confidence=EMAIL_CONFIDENCE[source],
        )
        person_store.record_email(
            conn,
            person.person_id,
            finding.email,
            source=finding.source,
            source_url=finding.source_url,
            confidence=finding.confidence,
        )
        return finding

    return EmailFinding()


def _looks_institutional(url: str) -> bool:
    lowered = (url or "").lower()
    return any(marker in lowered for marker in (".edu", ".ac.", "univ", "university"))

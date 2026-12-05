"""Email discovery: reading pages a researcher published, and the fetcher behind it."""

from __future__ import annotations

import pytest

from academia.core.errors import SourceError
from academia.core.models import Author, Person
from academia.referee import email_discovery
from academia.referee.emails import EMAIL_CONFIDENCE, NOT_FOUND
from academia.sources.orcid import Contact
from academia.store import db, person_store, profile_store


@pytest.fixture()
def conn(tmp_path):
    connection = db.connect(tmp_path / "e.db")
    yield connection
    connection.close()


def test_no_address_is_ever_generated_from_a_pattern(conn):
    person = Person(person_id="p", display_name="Grace Expert")
    finding = email_discovery.find_email(conn, person)
    assert not finding.found
    assert finding.source == NOT_FOUND
    assert finding.email == ""


def test_a_found_address_records_where_it_came_from(conn):
    person_id = person_store.upsert_person(
        conn, Author(name="Grace Expert", idx=0, openalex_id="A1")
    )
    person = profile_store.load_person(conn, person_id)

    pages = {"https://www.uni.ac.uk/people/grace": "Email: grace.expert@uni.ac.uk.example"}
    finding = email_discovery.find_email(
        conn, person, page_fetcher=pages.get, homepage_urls=list(pages)
    )
    assert finding.email == "grace.expert@uni.ac.uk.example"
    assert finding.source == "institutional_profile"
    assert finding.source_url.startswith("https://www.uni.ac.uk")
    assert finding.confidence >= 0.9

    stored = person_store.emails_of(conn, person_id)
    assert stored[0]["source_url"] == finding.source_url


def test_a_blocked_page_is_skipped_rather_than_retried(conn):
    person_id = person_store.upsert_person(
        conn, Author(name="Grace Expert", idx=0, openalex_id="A1")
    )
    person = profile_store.load_person(conn, person_id)

    attempts = []

    def fetcher(url):
        attempts.append(url)
        raise RuntimeError("403")

    finding = email_discovery.find_email(
        conn, person, page_fetcher=fetcher, homepage_urls=["https://blocked.example/"]
    )
    assert not finding.found
    assert attempts == ["https://blocked.example/"]


def test_a_stored_address_is_reused_without_fetching(conn):
    person_id = person_store.upsert_person(
        conn, Author(name="Grace Expert", idx=0, openalex_id="A1")
    )
    person_store.record_email(
        conn,
        person_id,
        "grace@uni.edu.example",
        source="published_corresponding",
        source_url="https://doi.org/10.1/x",
        confidence=0.95,
    )
    person = profile_store.load_person(conn, person_id)

    def explode(url):
        raise AssertionError("must not fetch when an address is already known")

    finding = email_discovery.find_email(
        conn, person, page_fetcher=explode, homepage_urls=["https://x/"]
    )
    assert finding.email == "grace@uni.edu.example"
    assert finding.source == "published_corresponding"


ORCID_EMAIL_PAYLOAD = {
    "email": [
        {"email": "private@example.org", "visibility": "LIMITED"},
        {"email": "ada.researcher@uni.edu.example", "visibility": "PUBLIC"},
    ]
}

ORCID_URLS_PAYLOAD = {
    "researcher-url": [
        {"url-name": "Lab", "url": {"value": "https://lab.example.org/ada"}},
        {"url-name": "Profile", "url": {"value": "https://www.uni.edu/staff/ada"}},
    ]
}


class StubOrcidContact:
    """An Orcid client that answers the two contact sections and nothing else."""

    def __init__(self, email=None, urls=None):
        self.payloads = {"email": email or {}, "researcher-urls": urls or {}}
        self.calls = []

    def _fetch(self, orcid, section, timeout):
        self.calls.append(section)
        return self.payloads.get(section, {})


def test_orcid_contact_reads_only_public_addresses():
    """ORCID defaults addresses to private; a limited one is not ours to use."""
    from academia.sources.orcid import Orcid

    client = Orcid()
    client._fetch = StubOrcidContact(ORCID_EMAIL_PAYLOAD, ORCID_URLS_PAYLOAD)._fetch
    contact = client.get_contact("0000-0002-1825-0097")

    assert contact.emails == ["ada.researcher@uni.edu.example"]
    assert contact.urls == ["https://lab.example.org/ada", "https://www.uni.edu/staff/ada"]


def test_orcid_contact_tolerates_an_empty_record():
    from academia.sources.orcid import Orcid

    client = Orcid()
    client._fetch = StubOrcidContact()._fetch
    contact = client.get_contact("0000-0002-1825-0097")

    assert contact.emails == []
    assert contact.urls == []


def test_page_fetcher_stops_hitting_a_host_that_keeps_failing():
    """The design circuit-breaks rather than retrying; a dead host must cost little."""
    from academia.referee.email_discovery import PageFetcher

    attempts = []

    def failing(url, source, timeout=0):
        attempts.append(url)
        raise SourceError("http_503", "page")

    fetcher = PageFetcher(getter=failing, delay=0.0, failure_budget=2)
    for index in range(6):
        fetcher(f"https://dead.example.org/{index}")

    assert len(attempts) == 2
    # A different host is unaffected by the first one's failures.
    fetcher("https://alive.example.org/a")
    assert len(attempts) == 3


def test_page_fetcher_truncates_an_oversized_page():
    from academia.referee.email_discovery import PageFetcher

    fetcher = PageFetcher(getter=lambda *a, **k: "x" * 10_000, delay=0.0, max_bytes=100)
    assert len(fetcher("https://example.org/big")) == 100


def test_page_fetcher_uses_browser_fallback_after_http_failure():
    from academia.referee.email_discovery import PageFetcher

    def failing(*args, **kwargs):
        raise SourceError("http_403", "page")

    fetcher = PageFetcher(
        getter=failing,
        fallback_getter=lambda url: (b"contact: ada@example.edu", "text/html", url),
        delay=0.0,
    )

    assert fetcher("https://publisher.example/paper") == "contact: ada@example.edu"


def test_page_fetcher_uses_transport_rescue_before_browser():
    from academia.referee.email_discovery import PageFetcher

    calls = []

    def failing(*args, **kwargs):
        raise SourceError("network_error", "page")

    def rescue(url, source, timeout=0):
        calls.append("rescue")
        return b"sabir@iba-suk.edu.pk.example", "text/html", url

    fetcher = PageFetcher(
        getter=failing,
        rescue_getter=rescue,
        fallback_getter=lambda url: calls.append("browser"),
        delay=0.0,
    )

    assert fetcher("https://university.example/profile") == "sabir@iba-suk.edu.pk.example"
    assert calls == ["rescue"]


def test_email_discovery_prefers_an_institutional_page_over_public_orcid(conn):
    """The documented precedence is institutional > lab > ORCID, not cheapest first."""
    person = Person(person_id="p1", display_name="Ada Researcher", orcid="0000-0002-1825-0097")
    person_store.upsert_person(
        conn, Author(name="Ada Researcher", idx=0, orcid="0000-0002-1825-0097")
    )
    person.person_id = person_store.upsert_person(
        conn, Author(name="Ada Researcher", idx=0, orcid="0000-0002-1825-0097")
    )

    pages = {
        "https://www.uni.edu/staff/ada": "Contact a.researcher@uni.edu.example for enquiries",
    }
    finding = email_discovery.discover_email(
        conn,
        person,
        contact=Contact(emails=["ada@gmail.com.example"], urls=list(pages)),
        fetcher=lambda url: pages.get(url, ""),
    )

    assert finding.email == "a.researcher@uni.edu.example"
    assert finding.source == "institutional_profile"
    assert finding.source_url == "https://www.uni.edu/staff/ada"


def test_email_discovery_falls_back_to_a_public_orcid_address(conn):
    person_id = person_store.upsert_person(
        conn, Author(name="Ada Researcher", idx=0, orcid="0000-0002-1825-0097")
    )
    person = Person(person_id=person_id, display_name="Ada Researcher")

    finding = email_discovery.discover_email(
        conn,
        person,
        contact=Contact(emails=["ada.researcher@uni.edu.example"], urls=[]),
        fetcher=None,
    )

    assert finding.email == "ada.researcher@uni.edu.example"
    assert finding.source == "orcid_public"
    assert finding.confidence == EMAIL_CONFIDENCE["orcid_public"]


def test_email_discovery_never_generates_an_address(conn):
    """A page with no matching address yields not_found, never a constructed one."""
    person_id = person_store.upsert_person(
        conn, Author(name="Ada Researcher", idx=0, openalex_id="A1")
    )
    person = Person(person_id=person_id, display_name="Ada Researcher")

    finding = email_discovery.discover_email(
        conn,
        person,
        contact=Contact(emails=[], urls=["https://www.uni.edu/staff/other"]),
        fetcher=lambda url: "Contact bob.other@uni.edu.example",
    )

    assert finding.email == ""
    assert finding.source == NOT_FOUND


def test_page_fetcher_blames_the_publisher_not_the_doi_redirector():
    """doi.org fronts almost every landing page; it must never trip the breaker."""
    from academia.referee.email_discovery import PageFetcher

    attempts = []

    def failing(url, source, timeout=0):
        attempts.append(url)
        raise SourceError("http_403", "page")

    fetcher = PageFetcher(getter=failing, delay=0.0, failure_budget=2)
    for index in range(5):
        fetcher(f"https://doi.org/10.3390/en{index}")

    # Failures cannot be attributed to a publisher that was never reached, so
    # they are not counted against the redirector either.
    assert len(attempts) == 5

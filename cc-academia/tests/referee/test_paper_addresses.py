"""Finding a reviewer's address in the literature they published.

The highest-confidence source is the corresponding-author footnote of their own
papers — it is where an editor would look by hand. Measured on a live sample:
publishers answer a direct PDF request with 403, but the open-access *landing
page* carries the address as HTML in 7 of 12 cases. So this reads landing pages,
not PDFs.
"""

from __future__ import annotations

from academia.core.models import Author, Paper, Person
from academia.referee import paper_addresses
from academia.store import paper_store, person_store, profile_store

from .pdf_fixtures import one_page_pdf, three_page_pdf

SPRINGER_PAGE = """
<html><body>
 <p>Correspondence to <a href="mailto:g.liu@ujs.edu.cn.example">Guohai Liu</a>.</p>
 <a href="mailto:journalpermissions@springernature.com">Permissions</a>
</body></html>
"""


def test_publisher_boilerplate_is_not_a_reviewer_address():
    """A landing page carries the journal's own addresses beside the author's."""
    found = paper_addresses.extract_page_emails(SPRINGER_PAGE)
    assert "g.liu@ujs.edu.cn.example" in found
    assert "journalpermissions@springernature.com" not in found


def _paper_with_author(conn, paper_id, person_name, *, corresponding, landing):
    paper = Paper(
        paper_id=paper_id,
        source="openalex",
        title=f"Work {paper_id}",
        year=2024,
        landing_page_url=landing,
    )
    paper.authors = [
        Author(name=person_name, idx=0, orcid="0000-0002-1825-0097", is_corresponding=corresponding)
    ]
    paper_store.ingest_paper(conn, paper)
    return paper


def test_email_is_taken_from_the_candidates_own_paper(conn):
    _paper_with_author(
        conn, "p1", "Guohai Liu", corresponding=True, landing="https://doi.org/10.1/x"
    )
    person = profile_store.load_person(
        conn,
        person_store.upsert_person(
            conn, Author(name="Guohai Liu", idx=0, orcid="0000-0002-1825-0097")
        ),
    )

    finding = paper_addresses.email_from_publications(
        conn, person, fetcher=lambda url: SPRINGER_PAGE
    )

    assert finding.email == "g.liu@ujs.edu.cn.example"
    assert finding.source == "published_corresponding"
    assert finding.source_url == "https://doi.org/10.1/x"


def test_a_co_authors_address_is_not_attributed_to_the_candidate(conn):
    """The footnote address belongs to whoever corresponded, not to every author."""
    _paper_with_author(
        conn, "p1", "Wenxiang Zhao", corresponding=False, landing="https://doi.org/10.1/x"
    )
    person = profile_store.load_person(
        conn,
        person_store.upsert_person(
            conn, Author(name="Wenxiang Zhao", idx=0, orcid="0000-0002-1825-0097")
        ),
    )

    finding = paper_addresses.email_from_publications(
        conn, person, fetcher=lambda url: SPRINGER_PAGE
    )

    assert finding.email == ""


def test_named_non_corresponding_author_address_has_its_own_source(conn):
    _paper_with_author(
        conn, "p1", "Yang Lu", corresponding=False, landing="https://example.edu/paper"
    )
    person = profile_store.load_person(
        conn,
        person_store.upsert_person(
            conn, Author(name="Yang Lu", idx=0, orcid="0000-0002-1825-0097")
        ),
    )

    finding = paper_addresses.email_from_publications(
        conn, person, fetcher=lambda url: "yanglu@bjtu.edu.cn.example"
    )

    assert finding.email == "yanglu@bjtu.edu.cn.example"
    assert finding.source == "published_author"


def test_unique_given_name_student_id_is_attributed_to_paper_author(conn):
    paper = Paper(
        paper_id="p1",
        source="openalex",
        title="Joint work",
        year=2025,
        pdf_url="https://example.edu/paper.pdf",
        authors=[
            Author(name="Musefiu Aderinola", idx=0),
            Author(name="Isiaka Shuaibu", idx=1, orcid="0000-0002-1825-0097"),
            Author(name="Nura Haladu", idx=2),
        ],
    )
    paper_store.ingest_paper(conn, paper)
    person = profile_store.load_person(
        conn,
        person_store.upsert_person(
            conn, Author(name="Isiaka Shuaibu", idx=1, orcid="0000-0002-1825-0097")
        ),
    )

    finding = paper_addresses.email_from_publications(
        conn, person, fetcher=lambda url: "isiaka_22000514@utp.edu.my.example"
    )

    assert finding.email == "isiaka_22000514@utp.edu.my.example"
    assert finding.source == "published_author"


def test_unique_one_character_full_name_typo_is_attributed(conn):
    paper = Paper(
        paper_id="p1",
        source="openalex",
        title="Joint work",
        year=2025,
        pdf_url="https://example.edu/paper.pdf",
        authors=[
            Author(name="Wei Wang", idx=0, orcid="0000-0002-1825-0097"),
            Author(name="Karthik Dhandapani", idx=1),
            Author(name="Yangyang Sun", idx=2),
        ],
    )
    paper_store.ingest_paper(conn, paper)
    person = profile_store.load_person(
        conn,
        person_store.upsert_person(
            conn, Author(name="Wei Wang", idx=0, orcid="0000-0002-1825-0097")
        ),
    )

    finding = paper_addresses.email_from_publications(
        conn, person, fetcher=lambda url: "weiwng@qti.qualcomm.com.example"
    )

    assert finding.email == "weiwng@qti.qualcomm.com.example"
    assert finding.source == "published_author"


def test_a_sole_address_is_not_assigned_to_the_wrong_co_corresponding_author(conn):
    """A source may mark several authors corresponding but print one address."""
    paper = Paper(
        paper_id="p1",
        source="openalex",
        title="Joint work",
        year=2024,
        landing_page_url="https://example.edu/paper",
        authors=[
            Author(name="Rundong Huang", idx=0, orcid="0000-0001-0000-0001", is_corresponding=True),
            Author(name="Chunhua Liu", idx=1, orcid="0000-0001-0000-0002", is_corresponding=True),
        ],
    )
    paper_store.ingest_paper(conn, paper)
    person_id = person_store.upsert_person(
        conn, Author(name="Chunhua Liu", idx=1, orcid="0000-0001-0000-0002")
    )
    person_store.upsert_person(
        conn, Author(name="Chun Hua Liu", idx=1, orcid="0000-0001-0000-0002")
    )
    person_store.upsert_person(
        conn, Author(name="Chun-Hua Liu", idx=1, orcid="0000-0001-0000-0002")
    )
    person = profile_store.load_person(conn, person_id)

    finding = paper_addresses.email_from_publications(
        conn,
        person,
        fetcher=lambda url: "Contact: rundhuang2@cityu.edu.hk.example",
    )

    assert finding.email == ""


def test_papers_where_the_candidate_corresponded_are_tried_first(conn):
    """Fetches cost a second each; the paper most likely to carry their address wins."""
    _paper_with_author(conn, "p1", "Ada Lead", corresponding=False, landing="https://a/1")
    _paper_with_author(conn, "p2", "Ada Lead", corresponding=True, landing="https://a/2")
    person = profile_store.load_person(
        conn,
        person_store.upsert_person(
            conn, Author(name="Ada Lead", idx=0, orcid="0000-0002-1825-0097")
        ),
    )

    order = []
    paper_addresses.email_from_publications(
        conn, person, fetcher=lambda url: order.append(url) or ""
    )

    assert order[0] == "https://a/2"


def test_nothing_is_fetched_without_a_landing_page(conn):
    _paper_with_author(conn, "p1", "Ada Lead", corresponding=True, landing="")
    person = profile_store.load_person(
        conn,
        person_store.upsert_person(
            conn, Author(name="Ada Lead", idx=0, orcid="0000-0002-1825-0097")
        ),
    )

    calls = []
    finding = paper_addresses.email_from_publications(
        conn, person, fetcher=lambda url: calls.append(url) or ""
    )

    assert calls == []
    assert finding.email == ""


# --------------------------------------------------------------- PDF path --


def test_a_footnote_printed_only_in_the_pdf_is_still_found():
    """Publishers render some author blocks nowhere but the PDF itself."""
    body = one_page_pdf("L. Author is with Some Uni (e-mail: l.author@some.edu.example).")

    assert paper_addresses.looks_like_pdf(body)
    assert "l.author@some.edu.example" in paper_addresses.extract_page_emails(
        paper_addresses.pdf_text(body)
    )


def test_publication_lookup_honours_the_configured_paper_budget(conn):
    person_id = person_store.upsert_person(
        conn, Author(name="Ada Budget", idx=0, openalex_id="A-budget")
    )
    for index in range(2):
        paper = Paper.build(
            title=f"Paper {index}",
            source="openalex",
            doi=f"10.1/budget-{index}",
            landing_page_url=f"https://example.edu/{index}",
            year=2026 - index,
        )
        paper.authors = [Author(name="Ada Budget", idx=0, openalex_id="A-budget")]
        paper_store.ingest_paper(conn, paper)
    person = profile_store.load_person(conn, person_id)
    calls = []

    paper_addresses.email_from_publications(
        conn,
        person,
        fetcher=lambda url: calls.append(url) or "",
        max_papers=1,
    )

    assert calls == ["https://example.edu/0"]


def test_corresponding_author_accepts_the_sole_opaque_address(conn):
    person_id = person_store.upsert_person(
        conn, Author(name="Ada Researcher", idx=0, openalex_id="A-opaque")
    )
    paper = Paper.build(
        title="Opaque directory identifiers",
        source="openalex",
        doi="10.1/opaque",
        landing_page_url="https://repository.example/paper",
    )
    paper.authors = [
        Author(name="Ada Researcher", idx=0, openalex_id="A-opaque", is_corresponding=True)
    ]
    paper_store.ingest_paper(conn, paper)
    person = profile_store.load_person(conn, person_id)

    finding = paper_addresses.email_from_publications(
        conn,
        person,
        fetcher=lambda url: "Correspondence: staff1234@example.edu",
    )

    assert finding.email == "staff1234@example.edu"


def test_pdf_ingest_reads_front_matter_and_end_biographies():
    body = three_page_pdf(
        "front matter front@uni.edu.example",
        "manuscript body body@uni.edu.example",
        "author biography back@uni.edu.example",
    )

    text = paper_addresses.pdf_text(body)

    assert "front@uni.edu.example" in text
    assert "back@uni.edu.example" in text


def test_html_bytes_are_not_mistaken_for_a_pdf():
    assert not paper_addresses.looks_like_pdf(
        b"<html><body>hi</body></html>", "text/html", "https://a/b"
    )


def test_a_url_ending_in_pdf_is_treated_as_one_even_without_a_content_type():
    assert paper_addresses.looks_like_pdf(b"", "", "https://repo.example/paper.pdf?download=1")


def test_the_fetcher_decodes_html_and_extracts_pdfs():
    from academia.referee.email_discovery import PageFetcher

    pdf = one_page_pdf("contact: someone@uni.edu.example")
    fetcher = PageFetcher(
        getter=lambda url, source, timeout=15: (pdf, "application/pdf", url), delay=0
    )
    assert "someone@uni.edu.example" in fetcher("https://repo.example/p.pdf")

    html = PageFetcher(
        getter=lambda url, source, timeout=15: (b"<p>a@b.edu.example</p>", "text/html", url),
        delay=0,
    )
    assert "a@b.edu.example" in html("https://example.edu/staff")


def test_oa_pdf_urls_are_hydrated_in_one_batch(tmp_path):
    from academia.core.models import Author, Paper
    from academia.referee.paper_addresses import hydrate_open_access_pdfs
    from academia.store import db, paper_store

    conn = db.connect(tmp_path / "oa.db")
    author = Author(name="Ada Researcher", idx=0, openalex_id="A1")
    paper = Paper.build(title="A paper", source="openalex", doi="10.1/A", authors=[author])
    paper_store.ingest_paper(conn, paper)
    person_id = conn.execute("SELECT person_id FROM authorships").fetchone()[0]

    changed = hydrate_open_access_pdfs(
        conn,
        [person_id],
        resolver=lambda dois: {dois[0]: "https://repo.example/a.pdf"},
    )

    assert changed == 1
    assert paper_store.get_paper(conn, paper.paper_id)["pdf_url"] == "https://repo.example/a.pdf"


def test_recent_publications_are_loaded_by_stable_author_id(conn):
    person_id = person_store.upsert_person(
        conn, Author(name="Ada Researcher", idx=0, openalex_id="A123")
    )
    person = profile_store.load_person(conn, person_id)
    seen = {}

    def load(author_id, **kwargs):
        seen.update(author_id=author_id, **kwargs)
        paper = Paper.build(title="Recent", source="openalex", doi="10.1/recent", year=2026)
        paper.authors = [Author(name="Ada Researcher", idx=0, openalex_id="A123")]
        return [paper]

    assert (
        paper_addresses.hydrate_recent_publications(
            conn, [person], year_from=2023, limit=8, loader=load
        )
        == 1
    )
    assert seen == {"author_id": "A123", "year_from": 2023, "limit": 8}
    assert conn.execute("SELECT count(*) FROM papers WHERE doi = '10.1/recent'").fetchone()[0] == 1


def test_an_editor_supplied_url_is_read_even_when_an_address_is_already_stored(tmp_path):
    """Handing back a better URL is the documented way to correct an address.

    ``discover_email`` short-circuited on anything already in the database, so
    the correction was fetched, matched — and then never looked at, because the
    function had returned several lines earlier. The stale address stayed put no
    matter how many times the editor re-ran enrich with the right page.
    """
    from academia.core.models import Author
    from academia.referee.email_discovery import discover_email
    from academia.store import db, person_store

    conn = db.connect(tmp_path / "e.db")
    person_id = person_store.upsert_person(
        conn, Author(name="Zaixin Song", idx=0, orcid="0000-0002-0599-3350")
    )
    person = Person(person_id=person_id, display_name="Zaixin Song")
    person_store.record_email(
        conn,
        person_id,
        "zaixisong2@cityu.edu.hk.example",
        source="orcid_public",
        confidence=0.7,
    )

    finding = discover_email(
        conn,
        person,
        fetcher=lambda url: "zaixin.song@polyu.edu.hk.example",
        extra_urls=["https://www.polyu.edu.hk/ise/people/academic-staff/zaixin-song/"],
    )

    assert finding.email == "zaixin.song@polyu.edu.hk.example"
    assert finding.source == "institutional_profile"


def test_a_supplied_orcid_url_uses_the_public_contact_api(conn):
    from academia.core.models import Author
    from academia.referee.email_discovery import discover_email
    from academia.sources.orcid import Contact
    from academia.store import person_store

    person_id = person_store.upsert_person(conn, Author(name="Eric Ho Tatt Wei", idx=0))
    person = Person(person_id=person_id, display_name="Eric Ho Tatt Wei")

    class PublicOrcid:
        def get_contact(self, orcid):
            assert orcid == "0000-0002-7590-1028"
            return Contact(emails=["hotattwei@utp.edu.my.example"])

    finding = discover_email(
        conn,
        person,
        extra_urls=["https://orcid.org/0000-0002-7590-1028"],
        orcid=PublicOrcid(),
    )

    assert finding.email == "hotattwei@utp.edu.my.example"
    assert finding.source == "orcid_public"


def test_an_opaque_email_is_attributed_from_a_unique_nearby_full_name(conn):
    from academia.core.models import Author
    from academia.referee.email_discovery import discover_email
    from academia.store import person_store

    person_id = person_store.upsert_person(conn, Author(name="Lianjie Ma", idx=0))
    person = Person(person_id=person_id, display_name="Lianjie Ma")
    page = "Contact: Lianjie Ma E-mail: mlj@mail.neu.edu.cn.example"

    finding = discover_email(
        conn,
        person,
        fetcher=lambda _: page,
        extra_urls=["https://example.edu/profile"],
    )

    assert finding.email == "mlj@mail.neu.edu.cn.example"


def test_every_address_found_is_kept_not_only_the_chosen_one(tmp_path):
    """A candidate often has two live addresses and the choice is the editor's.

    The corresponding-author footnote proves an address was theirs when the
    paper went out; the staff page of where they work now proves where they read
    mail today. Those disagree for anyone who has moved, so one pass that sees
    both has to store both — the report shows them side by side rather than
    silently discarding the one that lost on precedence.
    """
    from academia.core.models import Author
    from academia.referee.email_discovery import discover_email
    from academia.store import db, person_store

    conn = db.connect(tmp_path / "both.db")
    person_id = person_store.upsert_person(
        conn, Author(name="Zaixin Song", idx=0, orcid="0000-0002-0599-3350")
    )
    person = Person(person_id=person_id, display_name="Zaixin Song")

    pages = {
        "https://www.polyu.edu.hk/ise/people/academic-staff/zaixin-song/": "zaixin.song@polyu.edu.hk.example",
        "https://songlab.example.org/team": "zaixisong2@cityu.edu.hk.example",
    }
    discover_email(
        conn,
        person,
        fetcher=pages.get,
        extra_urls=list(pages),
    )

    stored = {row["email"] for row in person_store.emails_of(conn, person_id)}
    assert stored == {"zaixin.song@polyu.edu.hk.example", "zaixisong2@cityu.edu.hk.example"}


def test_a_settled_address_is_not_re_crawled_every_run(tmp_path, monkeypatch):
    """Re-reading every candidate's papers on every run costs minutes.

    The reason to look again is that the editor handed back a URL to look at.
    With nothing new supplied, what is already stored is the answer, and enrich
    stays as cheap on the tenth run as on the first.
    """
    from academia.core.models import Author
    from academia.referee.email_discovery import discover_email
    from academia.store import db, person_store

    conn = db.connect(tmp_path / "settled.db")
    person_id = person_store.upsert_person(
        conn, Author(name="Ada Researcher", idx=0, orcid="0000-0002-1825-0097")
    )
    person = Person(person_id=person_id, display_name="Ada Researcher")
    person_store.record_email(
        conn,
        person_id,
        "ada@uni.edu.example",
        source="institutional_profile",
        source_url="https://uni.edu/ada",
        confidence=0.9,
    )

    def refuse(*args, **kwargs):
        raise AssertionError("papers were re-crawled for a settled address")

    monkeypatch.setattr(paper_addresses, "email_from_publications", refuse)

    finding = discover_email(conn, person, fetcher=lambda url: "")

    assert finding.email == "ada@uni.edu.example"


def test_a_supplied_url_still_reopens_a_settled_address(tmp_path, monkeypatch):
    """The saving above must not switch the correction path back off."""
    from academia.core.models import Author
    from academia.referee.email_discovery import discover_email
    from academia.store import db, person_store

    conn = db.connect(tmp_path / "reopen.db")
    person_id = person_store.upsert_person(
        conn, Author(name="Zaixin Song", idx=0, orcid="0000-0002-0599-3350")
    )
    person = Person(person_id=person_id, display_name="Zaixin Song")
    person_store.record_email(
        conn,
        person_id,
        "zaixisong2@cityu.edu.hk.example",
        source="orcid_public",
        confidence=0.7,
    )
    monkeypatch.setattr(
        paper_addresses,
        "email_from_publications",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("publication recrawl")),
    )

    finding = discover_email(
        conn,
        person,
        fetcher=lambda url: "zaixin.song@polyu.edu.hk.example",
        extra_urls=["https://www.polyu.edu.hk/ise/people/academic-staff/zaixin-song/"],
    )

    assert finding.email == "zaixin.song@polyu.edu.hk.example"

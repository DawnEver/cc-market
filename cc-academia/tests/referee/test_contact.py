"""Finding a reviewer's address in the literature they published.

The highest-confidence source is the corresponding-author footnote of their own
papers — it is where an editor would look by hand. Measured on a live sample:
publishers answer a direct PDF request with 403, but the open-access *landing
page* carries the address as HTML in 7 of 12 cases. So this reads landing pages,
not PDFs.
"""

from __future__ import annotations

import pytest

from academia.core.models import Author, Paper, Person
from academia.referee import contact
from academia.store import db, paper_store, person_store, profile_store
from conftest import extra


@pytest.fixture()
def conn(tmp_path):
    connection = db.connect(tmp_path / "c.db")
    yield connection
    connection.close()


SPRINGER_PAGE = """
<html><body>
 <p>Correspondence to <a href="mailto:g.liu@ujs.edu.cn.example">Guohai Liu</a>.</p>
 <a href="mailto:journalpermissions@springernature.com">Permissions</a>
</body></html>
"""


def test_publisher_boilerplate_is_not_a_reviewer_address():
    """A landing page carries the journal's own addresses beside the author's."""
    found = contact.extract_page_emails(SPRINGER_PAGE)
    assert "g.liu@ujs.edu.cn.example" in found
    assert "journalpermissions@springernature.com" not in found


@pytest.mark.parametrize(
    "address",
    [
        "permissions@elsevier.com",
        "onlinelibrary@wiley.com",
        "support@mdpi.com",
        "reprints@ieee.org",
    ],
)
def test_known_publisher_domains_are_rejected(address):
    assert contact.is_publisher_address(address)


def test_a_university_address_is_not_rejected():
    assert not contact.is_publisher_address("g.liu@ujs.edu.cn.example")


def test_grouped_pdf_addresses_are_expanded_before_matching():
    from academia.referee.emails import extract_emails

    text = "Email: {justin.j.scheidler, thomas.tallerico, aaron.d.anderson-1}@nasa.gov.example"

    assert extract_emails(text) == [
        "justin.j.scheidler@nasa.gov.example",
        "thomas.tallerico@nasa.gov.example",
        "aaron.d.anderson-1@nasa.gov.example",
    ]


def test_common_public_address_obfuscation_is_normalized():
    from academia.referee.emails import extract_emails

    assert extract_emails("gabriel.weissitsch(at)jku.at.example") == [
        "gabriel.weissitsch@jku.at.example"
    ]


def test_pdf_spacing_and_fullwidth_at_are_normalized():
    from academia.referee.emails import extract_emails

    assert extract_emails("alice.smith @ example . edu") == ["alice.smith@example.edu"]
    assert extract_emails("alice.smith\uff20example.edu") == ["alice.smith@example.edu"]


def test_html_entities_and_cloudflare_email_are_decoded():
    from academia.referee.emails import extract_emails

    assert extract_emails("alice&#64;example&#46;edu") == ["alice@example.edu"]
    encoded = "6b0a0702080e2b0e130a061b070e450e0f1e"
    assert extract_emails(f'<a data-cfemail="{encoded}">protected</a>') == ["alice@example.edu"]


def test_email_split_across_html_elements_is_joined():
    from academia.referee.emails import extract_emails

    assert extract_emails("<span>alice.smith</span><i>@</i><span>example.edu</span>") == [
        "alice.smith@example.edu"
    ]


def test_email_fragments_do_not_join_the_next_block_heading():
    from academia.referee.emails import extract_emails

    page = "<div><span>jad23</span><span>@example.edu</span></div><h2>Masters</h2>"
    assert extract_emails(page) == ["jad23@example.edu"]


def test_visible_email_fragments_are_normalized_after_markup_removal():
    from academia.referee.emails import extract_emails

    page = "<div>jad23</div><div>[at]</div><div>example.edu</div><h2>Masters</h2>"
    assert extract_emails(page) == ["jad23@example.edu"]


def test_sentence_punctuation_does_not_turn_a_heading_into_a_domain():
    from academia.referee.emails import extract_emails

    page = "<p>jad23@example.edu.</p><h2>Masters</h2>"
    assert extract_emails(page) == ["jad23@example.edu"]


def test_numbered_initials_are_weak_and_ambiguous_matches_stay_blank():
    from academia.referee.emails import match_email_to_person, match_strength

    person = Person(person_id="p", display_name="Jane Ann Doe")
    assert match_strength("jad23@example.edu", person) == 1
    assert match_strength("jadx23@example.edu", person) == 0
    assert match_strength("ja23@example.edu", person) == 0
    assert match_email_to_person(["jad23@example.edu"], person) == "jad23@example.edu"
    assert match_email_to_person(["jad23@example.edu", "jad24@example.edu"], person) == ""
    short_given = Person(person_id="p2", display_name="Sa Ann Doe")
    assert match_strength("dsa23@example.edu", short_given) == 1


def test_percent_encoded_mailto_is_decoded():
    assert contact.extract_page_emails('<a href="mailto:alice.smith%40example.edu">') == [
        "alice.smith@example.edu"
    ]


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

    finding = contact.email_from_publications(conn, person, fetcher=lambda url: SPRINGER_PAGE)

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

    finding = contact.email_from_publications(conn, person, fetcher=lambda url: SPRINGER_PAGE)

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

    finding = contact.email_from_publications(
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

    finding = contact.email_from_publications(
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

    finding = contact.email_from_publications(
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

    finding = contact.email_from_publications(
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
    contact.email_from_publications(conn, person, fetcher=lambda url: order.append(url) or "")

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
    finding = contact.email_from_publications(
        conn, person, fetcher=lambda url: calls.append(url) or ""
    )

    assert calls == []
    assert finding.email == ""


# ------------------------------------------------------- the manual bridge


def test_lookup_worklist_names_who_is_missing_and_where_they_work(conn):
    """Automatic discovery tops out around a fifth of candidates in this field.

    Every structured source was measured: publisher landing pages 403 for IEEE,
    MDPI and IET; no repository copies exist; Crossref carries no addresses. So
    the remainder has to be looked up by a human or an agent with a search tool,
    and the tool's job is to hand over an actionable list rather than a column
    of "not found".
    """
    person_id = person_store.upsert_person(conn, Author(name="Guohai Liu", idx=0, openalex_id="A9"))
    profile_store.store_institution_for(
        conn, person_id, name="Jiangsu University", country_code="CN", is_current=True
    )
    person = profile_store.load_person(conn, person_id)

    items = contact.lookup_worklist([person])

    assert len(items) == 1
    assert items[0]["name"] == "Guohai Liu"
    assert items[0]["institution"] == "Jiangsu University"
    assert "Guohai Liu" in items[0]["suggested_query"]
    assert "Jiangsu University" in items[0]["suggested_query"]


def test_a_candidate_with_nothing_missing_drops_off_the_worklist(conn):
    person_id = person_store.upsert_person(conn, Author(name="Ada Found", idx=0, openalex_id="A1"))
    profile_store.store_institution_for(
        conn, person_id, name="Uni", role="Professor", is_current=True, source="orcid"
    )
    person = profile_store.load_person(conn, person_id)

    assert contact.lookup_worklist([person], resolved={person_id}) == []


def test_batch_homepages_are_read_from_a_file(tmp_path):
    """An agent resolving 30 candidates should not pass 30 command-line flags."""
    import json

    path = tmp_path / "homepages.json"
    path.write_text(
        json.dumps({"person-1": ["https://a.edu/x"], "person-2": "https://b.edu/y"}),
        encoding="utf-8",
    )

    assert contact.read_homepage_file(path) == {
        "person-1": ["https://a.edu/x"],
        "person-2": ["https://b.edu/y"],
    }


def test_lookup_answers_record_empty_searches_as_attempts(tmp_path):
    import json

    path = tmp_path / "lookups.json"
    path.write_text(
        json.dumps(
            {
                "person-1": {
                    "queries": ["Ada Lovelace faculty profile"],
                    "urls_seen": ["https://example.edu/search"],
                    "urls": [],
                    "outcome": "no_public_data",
                },
                "person-2": "https://example.edu/person-2",
            }
        ),
        encoding="utf-8",
    )

    lookups = contact.read_lookups(path)

    assert lookups.attempts[0].person_id == "person-1"
    assert lookups.attempts[0].outcome == "no_public_data"
    assert lookups.attempts[0].queries == ["Ada Lovelace faculty profile"]
    assert lookups.attempts[1].outcome == "found"
    assert lookups.attempts[1].urls_selected == ["https://example.edu/person-2"]


def test_lookup_coverage_distinguishes_unsearched_from_searched_empty():
    items = [{"person_id": f"person-{index}"} for index in range(5)]
    attempts = [
        contact.LookupAttempt(person_id="person-0", outcome="no_public_data"),
        contact.LookupAttempt(person_id="person-1", outcome="no_public_data"),
    ]

    annotated, summary = contact.annotate_lookup_status(items, attempts, total=5)

    assert summary == {"missing": 5, "resolved": 0, "never_searched": 3}
    assert [item["searched"] for item in annotated] == [True, True, False, False, False]
    assert annotated[0]["last_outcome"] == "no_public_data"
    assert annotated[2]["last_outcome"] == ""


def test_a_malformed_homepage_file_is_a_usage_error(tmp_path):
    from academia.core.errors import UsageError

    path = tmp_path / "bad.json"
    path.write_text('["not", "a", "mapping"]', encoding="utf-8")

    with pytest.raises(UsageError):
        contact.read_homepage_file(path)


# ------------------------------------------------ attributing to the right person


def test_initials_plus_surname_is_a_strong_match():
    from academia.referee.emails import match_strength

    person = Person(person_id="p", display_name="Anna Berg")
    assert match_strength("aberg@ujs.edu.cn.example", person) == 2
    assert match_strength("anna.berg@ujs.edu.cn.example", person) == 2


def test_two_letter_surname_and_punctuated_variants_are_normalized():
    from academia.referee.emails import match_strength

    yang_lu = Person(person_id="lu", display_name="Yang Lu", names=["Lu, Yang"])
    qiang_li = Person(person_id="li", display_name="Qiang Li", names=["Li Qiang"])

    assert match_strength("yanglu@bjtu.edu.cn.example", yang_lu) == 2
    assert match_strength("liqiang@njust.edu.cn.example", qiang_li) == 2


def test_a_bare_surname_is_only_a_weak_match():
    from academia.referee.emails import match_strength

    person = Person(person_id="p", display_name="Guohai Liu")
    assert match_strength("wei.liu@ujs.edu.cn.example", person) == 1
    assert match_strength("zhang@ujs.edu.cn.example", person) == 0


def test_a_directory_page_does_not_attribute_a_namesakes_address():
    """A department listing carries dozens of addresses and several surnames.

    Matching on the surname alone is how an invitation reaches the wrong Liu.
    """
    from academia.referee.emails import match_email_to_person

    person = Person(person_id="p", display_name="Guohai Liu")
    directory = [
        "wei.liu@ujs.edu.cn.example",
        "hui.liu@ujs.edu.cn.example",
        "zhang@ujs.edu.cn.example",
    ]

    assert match_email_to_person(directory, person) == ""


def test_the_right_person_is_still_found_on_a_directory_page():
    from academia.referee.emails import match_email_to_person

    person = Person(person_id="p", display_name="Anna Berg")
    directory = [
        "wei.berg@ujs.edu.cn.example",
        "aberg@ujs.edu.cn.example",
        "zhang@ujs.edu.cn.example",
    ]

    assert match_email_to_person(directory, person) == "aberg@ujs.edu.cn.example"


def test_a_sole_weak_match_on_a_personal_page_is_accepted():
    """On someone's own profile page there is no one else it could belong to."""
    from academia.referee.emails import match_email_to_person

    person = Person(person_id="p", display_name="Guohai Liu")
    assert match_email_to_person(["liu@ujs.edu.cn.example"], person) == "liu@ujs.edu.cn.example"


def test_a_sole_surname_match_is_not_attributed_on_a_coauthored_paper():
    from academia.referee.emails import match_email_to_person

    person = Person(person_id="p", display_name="Syed Sabir Hussain Bukhari")
    assert not match_email_to_person(["asif.hussain@example.edu"], person, allow_weak=False)


def test_a_page_on_the_institutions_own_domain_is_an_institutional_profile():
    """mcmaster.ca is a university even though the domain does not say so."""
    from academia.referee.email_discovery import email_source_for

    assert (
        email_source_for(
            "https://www.eng.mcmaster.ca.example/ece/faculty/x", "bilginb@mcmaster.ca.example"
        )
        == "institutional_profile"
    )
    assert (
        email_source_for("https://somelab.example.org/team", "person@gmail.com.example")
        == "lab_homepage"
    )


# ------------------------------------------------- supplying a verified rank


def test_lookups_accept_a_rank_with_its_source(tmp_path):
    """A regex cannot read a staff page, but whoever is looking at it can.

    The rank still has to be *found*: it is recorded with the URL that stated
    it, exactly like an address, so a dossier stays checkable.
    """
    import json

    path = tmp_path / "lookups.json"
    path.write_text(
        json.dumps(
            {
                "person-1": {
                    "urls": ["https://www.eng.mcmaster.ca.example/ece/faculty/dr-berker-bilgin/"],
                    "rank": "associate_professor",
                    "rank_source": "https://www.eng.mcmaster.ca.example/ece/faculty/dr-berker-bilgin/",
                },
                "person-2": "https://a.edu/x",
            }
        ),
        encoding="utf-8",
    )

    lookups = contact.read_lookups(path)

    assert lookups.urls["person-1"] == [
        "https://www.eng.mcmaster.ca.example/ece/faculty/dr-berker-bilgin/"
    ]
    assert lookups.urls["person-2"] == ["https://a.edu/x"]
    assert lookups.ranks["person-1"][0] == "associate_professor"
    assert lookups.ranks["person-1"][1].endswith("dr-berker-bilgin/")


def test_doctorate_years_arrive_with_the_page_that_stated_them(tmp_path):
    """Without an enrolment year the doctoral floor has nothing to measure."""
    import json

    path = tmp_path / "lookups.json"
    path.write_text(
        json.dumps(
            {
                "person-1": {
                    "rank": "phd_student",
                    "rank_source": "https://lab.example/people",
                    "phd_start_year": 2022,
                    "doctorate_institution": "Some Uni",
                    "doctorate_source": "https://ieeexplore.ieee.org/document/1",
                }
            }
        ),
        encoding="utf-8",
    )

    institution, year_from, year_to, source = contact.read_lookups(path).doctorates["person-1"]
    assert (institution, year_from, year_to) == ("Some Uni", 2022, None)
    assert source.endswith("/document/1")


def test_a_doctorate_year_without_a_source_is_refused(tmp_path):
    """Same rule as a rank and an address: the claim travels with its page."""
    import json

    from academia.core.errors import UsageError

    path = tmp_path / "l.json"
    path.write_text(json.dumps({"person-1": {"phd_year": 2015}}), encoding="utf-8")

    with pytest.raises(UsageError, match="doctorate_source"):
        contact.read_lookups(path)


def test_an_implausible_doctorate_year_stops_the_run(tmp_path):
    import json

    from academia.core.errors import UsageError

    path = tmp_path / "l.json"
    path.write_text(
        json.dumps({"person-1": {"phd_year": 15, "doctorate_source": "https://a"}}),
        encoding="utf-8",
    )

    with pytest.raises(UsageError, match="plausible year"):
        contact.read_lookups(path)


def test_a_corrected_affiliation_arrives_with_its_page(tmp_path):
    """A bibliographic database can attach someone to the wrong institution."""
    import json

    path = tmp_path / "l.json"
    path.write_text(
        json.dumps(
            {
                "person-1": {
                    "institution": "University of Sheffield",
                    "institution_country": "gb",
                    "institution_source": "https://sheffield.ac.uk/eee/people/x",
                }
            }
        ),
        encoding="utf-8",
    )

    name, country, source = contact.read_lookups(path).affiliations["person-1"]
    assert (name, country) == ("University of Sheffield", "GB")
    assert source.startswith("https://sheffield")


def test_an_affiliation_without_a_source_is_refused(tmp_path):
    import json

    from academia.core.errors import UsageError

    path = tmp_path / "l.json"
    path.write_text(json.dumps({"person-1": {"institution": "Somewhere"}}), encoding="utf-8")

    with pytest.raises(UsageError, match="institution_source"):
        contact.read_lookups(path)


def test_a_rank_without_a_source_is_refused(tmp_path):
    """An unsourced claim about someone's job has no place in a dossier."""
    import json

    from academia.core.errors import UsageError

    path = tmp_path / "l.json"
    path.write_text(json.dumps({"person-1": {"rank": "professor"}}), encoding="utf-8")

    with pytest.raises(UsageError, match="rank_source"):
        contact.read_lookups(path)


def test_an_unrecognised_rank_is_refused_rather_than_ignored(tmp_path):
    """A typo that silently vanishes is worse than one that stops the run."""
    import json

    from academia.core.errors import UsageError

    path = tmp_path / "l.json"
    path.write_text(
        json.dumps({"person-1": {"rank": "assocaite_professor", "rank_source": "https://a"}}),
        encoding="utf-8",
    )

    with pytest.raises(UsageError, match="assocaite_professor"):
        contact.read_lookups(path)


def test_the_worklist_says_what_each_candidate_is_missing(conn):
    person_id = person_store.upsert_person(conn, Author(name="Ada Gap", idx=0, openalex_id="A8"))
    profile_store.store_institution_for(
        conn, person_id, name="Uni", country_code="GB", is_current=True
    )
    person = profile_store.load_person(conn, person_id)

    items = contact.lookup_worklist([person])

    assert items[0]["needs"] == ["email", "position"]


def test_a_candidate_needing_only_a_position_says_so(conn):
    person_id = person_store.upsert_person(conn, Author(name="Ada Mail", idx=0, openalex_id="A9"))
    person = profile_store.load_person(conn, person_id)

    items = contact.lookup_worklist([person], resolved={person_id})

    assert items[0]["needs"] == ["position"]


# --------------------------------------------------------------- PDF path --


def _one_page_pdf(text: str) -> bytes:
    """A real PDF, so the reader is exercised rather than a stub of it."""
    fitz = pytest.importorskip(**extra("pdf", module="fitz"))
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    return document.tobytes()


def _three_page_pdf(*texts: str) -> bytes:
    fitz = pytest.importorskip(**extra("pdf", module="fitz"))
    document = fitz.open()
    for text in texts:
        page = document.new_page()
        page.insert_text((72, 72), text)
    return document.tobytes()


def test_a_footnote_printed_only_in_the_pdf_is_still_found():
    """Publishers render some author blocks nowhere but the PDF itself."""
    body = _one_page_pdf("L. Author is with Some Uni (e-mail: l.author@some.edu.example).")

    assert contact.looks_like_pdf(body)
    assert "l.author@some.edu.example" in contact.extract_page_emails(contact.pdf_text(body))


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

    contact.email_from_publications(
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

    finding = contact.email_from_publications(
        conn,
        person,
        fetcher=lambda url: "Correspondence: staff1234@example.edu",
    )

    assert finding.email == "staff1234@example.edu"


def test_pdf_ingest_reads_front_matter_and_end_biographies():
    body = _three_page_pdf(
        "front matter front@uni.edu.example",
        "manuscript body body@uni.edu.example",
        "author biography back@uni.edu.example",
    )

    text = contact.pdf_text(body)

    assert "front@uni.edu.example" in text
    assert "back@uni.edu.example" in text


def test_html_bytes_are_not_mistaken_for_a_pdf():
    assert not contact.looks_like_pdf(b"<html><body>hi</body></html>", "text/html", "https://a/b")


def test_a_url_ending_in_pdf_is_treated_as_one_even_without_a_content_type():
    assert contact.looks_like_pdf(b"", "", "https://repo.example/paper.pdf?download=1")


def test_the_fetcher_decodes_html_and_extracts_pdfs():
    from academia.referee.email_discovery import PageFetcher

    pdf = _one_page_pdf("contact: someone@uni.edu.example")
    fetcher = PageFetcher(
        getter=lambda url, source, timeout=15: (pdf, "application/pdf", url), delay=0
    )
    assert "someone@uni.edu.example" in fetcher("https://repo.example/p.pdf")

    html = PageFetcher(
        getter=lambda url, source, timeout=15: (b"<p>a@b.edu.example</p>", "text/html", url),
        delay=0,
    )
    assert "a@b.edu.example" in html("https://example.edu/staff")


def test_an_all_initials_local_part_is_a_weak_match():
    """ "gww" is Geng Wei Wei, and "ys" is Yilmaz Sozer.

    An address that is nothing but the person's initials is the ordinary form on
    Chinese university staff pages and on plenty of US ones. Scoring it zero
    discarded a correct address that was sitting in plain sight on the page we
    had already fetched. It is only ever *weak*: on a directory listing, initials
    collide even more readily than surnames do, so the sole-match rule still
    decides whether it is used.
    """
    from academia.referee.emails import match_strength

    geng = Person(person_id="p", display_name="Weiwei Geng")
    assert match_strength("gww@njust.edu.cn.example", geng) == 1

    sozer = Person(person_id="p", display_name="Yilmaz Sozer")
    assert match_strength("ys@uakron.edu.example", sozer) == 1


def test_initials_belonging_to_someone_else_are_not_a_match():
    from academia.referee.emails import match_strength

    geng = Person(person_id="p", display_name="Weiwei Geng")
    assert match_strength("apsc-zzr@nuaa.edu.cn.example", geng) == 0
    assert match_strength("gg@example.edu", geng) == 0


def test_a_sole_initials_address_on_a_staff_page_is_accepted():
    from academia.referee.emails import match_email_to_person

    geng = Person(person_id="p", display_name="Weiwei Geng")
    page = ["apsc-zzr@nuaa.edu.cn.example", "gww@njust.edu.cn.example"]

    assert match_email_to_person(page, geng) == "gww@njust.edu.cn.example"


def test_a_package_version_is_not_an_address():
    """ "bootstrap@5.1.3" sits in the <script> tags of most modern staff pages.

    It has the shape of an address and none of the substance. A real top-level
    domain is alphabetic, which is enough to tell the two apart.
    """
    from academia.referee.emails import extract_emails

    page = "bootstrap@5.1.3 jquery-ui@6.0 ys@uakron.edu.example"

    assert extract_emails(page) == ["ys@uakron.edu.example"]


def test_oa_pdf_urls_are_hydrated_in_one_batch(tmp_path):
    from academia.core.models import Author, Paper
    from academia.referee.contact import hydrate_open_access_pdfs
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
        contact.hydrate_recent_publications(conn, [person], year_from=2023, limit=8, loader=load)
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


def test_enrich_parser_accepts_browser_channel():
    from academia.cli.dispatch import build_parser

    args = build_parser().parse_args(
        ["referee", "enrich", "--slug", "paper", "--browser", "--browser-channel", "chrome"]
    )

    assert args.browser_channel == "chrome"


def test_enrich_parser_accepts_target_people():
    from academia.cli.dispatch import build_parser

    args = build_parser().parse_args(
        [
            "referee",
            "enrich",
            "--slug",
            "paper",
            "--person-id",
            "person-a",
            "--person-id",
            "person-b",
        ]
    )

    assert args.person_id == ["person-a", "person-b"]


def test_targeted_enrichment_preserves_other_people():
    from academia.referee.enrich import merge_person_rows

    existing = [
        {"person_id": "person-a", "email": {"email": "old@a.edu.example"}},
        {"person_id": "person-b", "email": {"email": "b@b.edu.example"}},
    ]
    updates = [{"person_id": "person-a", "email": {"email": "new@a.edu.example"}}]

    assert merge_person_rows(existing, updates) == [
        {"person_id": "person-a", "email": {"email": "new@a.edu.example"}},
        {"person_id": "person-b", "email": {"email": "b@b.edu.example"}},
    ]


def test_author_proximity_uses_visible_html_not_markup():
    from academia.core.models import Person
    from academia.referee.emails import match_email_in_text

    person = Person(person_id="person-sabir", display_name="Syed Sabir Hussain Bukhari")
    markup = "x" * 500
    page = (
        "<section><h2>Syed Sabir Hussain Bukhari</h2>"
        f'<div data-layout="{markup}" class="contact">'
        "<span>Email</span>: sabir@iba-suk.edu.pk.example</div></section>"
    )

    assert match_email_in_text(page, person) == "sabir@iba-suk.edu.pk.example"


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


def test_proximity_does_not_choose_between_multiple_nearby_addresses(conn):
    from academia.referee.emails import match_email_in_text

    person = Person(person_id="p", display_name="Ada Expert")
    text = "Ada Expert; lab@uni.edu.example; assistant@uni.edu.example"

    assert match_email_in_text(text, person) == ""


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
    from academia.referee import contact as contact_module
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

    monkeypatch.setattr(contact_module, "email_from_publications", refuse)

    finding = discover_email(conn, person, fetcher=lambda url: "")

    assert finding.email == "ada@uni.edu.example"


def test_a_supplied_url_still_reopens_a_settled_address(tmp_path, monkeypatch):
    """The saving above must not switch the correction path back off."""
    from academia.core.models import Author
    from academia.referee import contact as contact_module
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
        contact_module,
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


def test_pdf_text_falls_back_when_the_layout_reader_is_absent(monkeypatch):
    """CI excludes the git-only reader, and so does any offline install.

    Going dark there would mean an address printed only in a PDF footnote — the
    one the editorial system does not already have — silently stops being
    found, with a debug line as the only trace.
    """
    pytest.importorskip(**extra("pdf", module="fitz"))
    import builtins

    real_import = builtins.__import__

    def without_ingest(name, *args, **kwargs):
        if name == "paper_pdf_ingest":
            raise ImportError("no git dependency here")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_ingest)

    assert "fallback@uni.edu.example" in contact.pdf_text(
        _one_page_pdf("write to fallback@uni.edu.example")
    )


def test_pdf_front_pages_bounds_the_pages_read_but_keeps_the_last_page():
    """A long PDF is cut to its first pages plus the biography page."""
    body = _three_page_pdf(
        "front matter front@uni.edu.example",
        "manuscript body body@uni.edu.example",
        "author biography back@uni.edu.example",
    )

    text = contact.pdf_text(body, front_pages=1)

    assert "front@uni.edu.example" in text
    assert "body@uni.edu.example" not in text
    assert "back@uni.edu.example" in text
    assert "body@uni.edu.example" in contact.pdf_text(body, front_pages=0)

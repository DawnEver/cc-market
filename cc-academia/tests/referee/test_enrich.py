"""Front-matter parsing and enrichment, including the rules about what is refused."""

from __future__ import annotations

import pathlib

import pytest

from academia.core import extras
from academia.core.models import Author, Person
from academia.documents import pdf as ingest_pdf
from academia.referee import enrich
from academia.store import db, manuscript_store, person_store, profile_store

FIRST_PAGE = """
IEEE TRANSACTIONS ON INDUSTRIAL ELECTRONICS, VOL. 73, NO. 4, APRIL 2026

Torque Ripple Suppression in Permanent Magnet Synchronous Motor Drives

Grace Expert, Senior Member, IEEE, and Ravi Junior, Member, IEEE

Abstract—This paper proposes a torque ripple suppression scheme for
permanent magnet synchronous motor drives used in traction applications.
Experimental results confirm the reduction.

Index Terms—Torque ripple, permanent magnet machines, traction drives.

I. INTRODUCTION
Torque ripple degrades ride comfort in electric vehicles, and the body of the
paper continues from here for many pages.
"""


@pytest.fixture()
def conn(tmp_path):
    connection = db.connect(tmp_path / "e.db")
    yield connection
    connection.close()


# ------------------------------------------------------------ front matter


def test_front_matter_extracts_title_abstract_and_keywords():
    parsed = ingest_pdf.parse_front_matter(FIRST_PAGE)
    assert "Torque Ripple Suppression" in parsed["title"]
    assert parsed["abstract"].startswith("This paper proposes")
    assert "Torque ripple" in parsed["keywords"]


def test_front_matter_stops_the_abstract_before_the_introduction():
    parsed = ingest_pdf.parse_front_matter(FIRST_PAGE)
    assert "INTRODUCTION" not in parsed["abstract"]
    assert "ride comfort" not in parsed["abstract"]


def test_front_matter_ignores_the_all_caps_running_head():
    parsed = ingest_pdf.parse_front_matter(FIRST_PAGE)
    assert "IEEE TRANSACTIONS" not in parsed["title"]


COVER_SHEET = """
Regular Paper
A Rotating Load Reconstruction Method to Predict Dominant
Electromagnetic Noise Orders in Double-Rotor Single-Stator
AFPM Machine
Submission ID
e94bacb1
Authors
Mr. Liming Liu
"""

WRAPPED_FRONT_PAGE = """
1
> REPLACE THIS LINE WITH YOUR MANUSCRIPT ID NUMBER (DOUBLE-CLICK HERE TO EDIT) <

A Rotating Load Reconstruction Method to Predict
Dominant Electromagnetic Noise Orders in Double-
Rotor Single-Stator AFPM Machine

Liming Liu, Lingyun Shao, Zhuoran Zhang, Zhongze Wu, and Wei Hua

Abstract�In double-rotor single-stator axial-flux permanent-magnet machines,
electromagnetic forces acting on rotor surfaces are the main excitation sources.

Index Terms�Axial flux machine, electromagnetic noise.

I. INTRODUCTION
"""


def test_front_matter_joins_a_title_wrapped_across_lines():
    parsed = ingest_pdf.parse_front_matter(WRAPPED_FRONT_PAGE)
    assert parsed["title"] == (
        "A Rotating Load Reconstruction Method to Predict Dominant "
        "Electromagnetic Noise Orders in Double-Rotor Single-Stator AFPM Machine"
    )


def test_front_matter_strips_the_replacement_character_after_abstract():
    parsed = ingest_pdf.parse_front_matter(WRAPPED_FRONT_PAGE)
    assert parsed["abstract"].startswith("In double-rotor")
    assert parsed["keywords"][0] == "Axial flux machine"


def test_front_matter_page_skips_a_submission_cover_sheet():
    assert ingest_pdf.select_front_matter_page([COVER_SHEET, "", WRAPPED_FRONT_PAGE]) == 2


def test_front_matter_page_falls_back_to_the_first_page():
    assert ingest_pdf.select_front_matter_page([COVER_SHEET, "nothing here"]) == 0


def test_front_matter_recovers_a_doi_when_present():
    parsed = ingest_pdf.parse_front_matter("Digital Object Identifier 10.1109/TIE.2026.1234567")
    assert parsed["doi"] == "10.1109/tie.2026.1234567"


def test_front_matter_returns_empty_rather_than_guessing():
    parsed = ingest_pdf.parse_front_matter("")
    assert parsed["title"] == ""
    assert parsed["abstract"] == ""


def test_decomposition_refuses_without_the_optional_extra(tmp_path, monkeypatch):
    """A half-decomposed directory reads as success to every later step."""
    from academia.core.errors import UsageError

    monkeypatch.setitem(extras.MODULES, "pdf", "academia_no_such_module")
    with pytest.raises(UsageError):
        ingest_pdf.decompose(tmp_path / "x.pdf", tmp_path / "out")


RUN_ON_FRONT_PAGE = """
A Rotating Load Reconstruction Method to Predict
Dominant Electromagnetic Noise Orders
Liming Liu, Lingyun Shao, and Wei Hua
School of Electrical Engineering, Southeast University, Nanjing 210096, China
This paper proposes a rotating electromagnetic load reconstruction method that
directly predicts the dominant noise orders without spatial-order decomposition,
and validates it against acoustic measurements on a prototype machine.
"""


def test_title_does_not_absorb_authors_affiliations_or_prose():
    """The joined title is written to sanitized.json and read by every later stage.

    Extractors routinely emit a front page with no blank lines and no IEEE
    membership byline. Appending every contiguous line then walks the title
    straight through the author list into the abstract — carrying manuscript
    body text past the one command allowed to see it.
    """
    parsed = ingest_pdf.parse_front_matter(RUN_ON_FRONT_PAGE)
    title = parsed["title"]

    assert title.startswith("A Rotating Load Reconstruction Method")
    assert "Liming Liu" not in title
    assert "Southeast University" not in title
    assert "This paper proposes" not in title


def test_title_is_bounded_even_when_nothing_looks_like_a_boundary():
    lines = "\n".join(f"Continuation line number {i} of an endless block" for i in range(40))
    parsed = ingest_pdf.parse_front_matter(lines)
    assert len(parsed["title"].split()) <= ingest_pdf.TITLE_WORD_LIMIT


def test_a_title_with_a_comma_is_not_mistaken_for_an_author_list():
    parsed = ingest_pdf.parse_front_matter(
        "Design, analysis and control of axial flux machines\n\nAbstract—Body follows."
    )
    assert parsed["title"] == "Design, analysis and control of axial flux machines"


def test_cover_pages_are_counted_so_decomposition_can_skip_them():
    """An editorial cover sheet has headings, so a splitter treats it as the paper.

    A live TTE submission decomposed into "Authors", "Additional Information"
    and "Files for Peer Review" — the Atypon cover — with the actual manuscript
    nowhere in the section list.
    """
    cover = "Regular Paper\nSubmission ID\nAuthors\nMr. Liming Liu\n"
    paper = "A Rotating Load Reconstruction Method\n\nAbstract\u2014In double-rotor machines...\n"

    assert ingest_pdf.cover_page_count([cover, paper]) == 1
    assert ingest_pdf.cover_page_count([paper, "body text"]) == 0
    assert ingest_pdf.cover_page_count(["no abstract anywhere", "still none"]) == 0


# ------------------------------------------------------- submitting authors


COVER_AUTHORS = """
Regular Paper
A Rotating Load Reconstruction Method to Predict Dominant
Electromagnetic Noise Orders in Double-Rotor Single-Stator
AFPM Machine
Submission ID
e94bacb1-3cd2-49d0-bd47-f260156eae60
Submission Version
Initial Submission
PDF Generation
19 Aug 2026 02:22:09 EST by Atypon ReX
Authors
Mr. Liming Liu
Affiliations
\ufffd the School of Electrical Engineering, Southeast
University, Nanjing 210096, China
Dr. Lingyun Shao
Corresponding Author
Submitting Author
ORCiD
https://orcid.org/0000-0002-6072-0849
Affiliations
\ufffd the College of Automation Engineering, Nanjing
University of Aeronautics and Astronautics, Nanjing
211106, China
Prof. Wei Hua
Affiliations
\ufffd the School of Electrical Engineering, Southeast
University, Nanjing 210096, China
For consideration in IEEE Transactions on Transportation Electrification
Page 1 of 12
"""


def test_cover_sheet_authors_are_extracted_with_affiliations():
    """COI cannot work without the author list, and asking for it by hand is
    exactly where it gets forgotten — leaving every conflict rule vacuous."""
    authors = ingest_pdf.parse_cover_authors(COVER_AUTHORS)

    assert [a.name for a in authors] == ["Liming Liu", "Lingyun Shao", "Wei Hua"]
    assert "Southeast University" in authors[0].affiliation
    assert "Nanjing University of Aeronautics" in authors[1].affiliation
    assert authors[0].country == "CN"


def test_the_corresponding_authors_orcid_is_captured():
    authors = ingest_pdf.parse_cover_authors(COVER_AUTHORS)
    assert authors[1].orcid == "0000-0002-6072-0849"
    assert authors[0].orcid == ""


def test_honorifics_are_stripped_from_author_names():
    authors = ingest_pdf.parse_cover_authors(COVER_AUTHORS)
    assert not any(a.name.startswith(("Mr.", "Dr.", "Prof.")) for a in authors)


def test_a_page_with_no_author_block_yields_nothing():
    assert ingest_pdf.parse_cover_authors("Just a title\n\nAbstract—text") == []


BYLINE_PAGE = """
A Rotating Load Reconstruction Method to Predict
Dominant Electromagnetic Noise Orders

Liming Liu, Lingyun Shao, Zhuoran Zhang, Zhongze Wu, and Wei Hua

Abstract\ufffdIn double-rotor machines...
"""


def test_the_byline_is_read_when_there_is_no_cover_sheet():
    """Not every submission arrives through an editorial system."""
    authors = ingest_pdf.parse_byline_authors(BYLINE_PAGE)

    assert [a.name for a in authors] == [
        "Liming Liu",
        "Lingyun Shao",
        "Zhuoran Zhang",
        "Zhongze Wu",
        "Wei Hua",
    ]


def test_ieee_membership_grades_are_not_read_as_names():
    authors = ingest_pdf.parse_byline_authors(
        "Title Of The Paper Here\n\n"
        "Grace Expert, Senior Member, IEEE, and Ravi Junior, Member, IEEE\n\n"
        "Abstract\u2014text"
    )
    assert [a.name for a in authors] == ["Grace Expert", "Ravi Junior"]


#: An Atypon ReX cover, laid out as the live TTE submissions are: the title
#: above the submission id, the keyword list running across the page break, and
#: the paper's own first page carrying the IEEE template placeholder where the
#: title should be.
REX_COVER = """
Regular Paper
Integrated Thermal Design of Hybrid Winding and
Oil-Immersed In-Slot Cooling for High-Power-Density
Permanent Magnet Propulsion Motors
Submission ID
dec53079-9759-4600-a913-5f874183898c
Submission Version
Initial Submission
Authors
Prof. Huamin Gao
Affiliations
• Nanjing University of Aeronautics and Astronautics
• Southwest Jiaotong University
Dr. Weikang Huang
Affiliations
• Nanjing University of Aeronautics and Astronautics
Additional Information
Keywords
Aircraft propulsion
For consideration in IEEE Transactions on Transportation Electrification
Page 2 of 13
Electric machines
Permanent magnet machines
Subject Category
Electric Machines and Drives
"""


def test_the_cover_title_is_read_when_the_paper_page_has_none():
    """A proof whose template placeholder was never edited has no title of its
    own, and the cover's is the complete one anyway."""
    assert ingest_pdf.parse_cover_title(REX_COVER) == (
        "Integrated Thermal Design of Hybrid Winding and Oil-Immersed In-Slot "
        "Cooling for High-Power-Density Permanent Magnet Propulsion Motors"
    )


def test_a_page_without_the_submission_label_yields_no_cover_title():
    assert ingest_pdf.parse_cover_title("Just a title" + chr(10) * 2 + "Abstract text") == ""


def test_the_cover_keyword_list_survives_the_covers_own_page_break():
    """Author-entered keywords, one per line, with a running head in the middle
    of the list. The manuscript's own Index Terms sit against the introduction
    and a live run read two sentences of it as keywords."""
    assert ingest_pdf.parse_cover_keywords(REX_COVER) == [
        "Aircraft propulsion",
        "Electric machines",
        "Permanent magnet machines",
    ]


def test_the_cover_author_block_ends_before_the_next_heading():
    """`Additional Information` parsed as a fifth author while _COVER_END held a
    literal backspace where a word boundary was meant, so it matched nothing."""
    authors = ingest_pdf.parse_cover_authors(REX_COVER)

    assert [a.name for a in authors] == ["Huamin Gao", "Weikang Huang"]


def test_an_affiliation_bullet_is_never_read_as_a_name():
    """ "universit" cannot be followed by a word boundary, so for a while the
    pattern that recognises an institution recognised no university at all and
    a second affiliation line became an author."""
    assert not ingest_pdf._looks_like_a_name("• Southwest Jiaotong University")
    assert not ingest_pdf._looks_like_a_name("Ruhr-Universitaet Bochum")
    assert not ingest_pdf._looks_like_a_name("Key Laboratory Of Things")
    assert ingest_pdf._looks_like_a_name("Prof. Huimin Zhao")


def test_no_regex_in_the_ingest_module_carries_a_control_character():
    """A word boundary written outside a raw string collapses into a literal
    backspace, and the pattern then silently matches nothing. Two shipped
    patterns did. Cheap to assert, and invisible in review otherwise."""
    import re as _re

    source = pathlib.Path(ingest_pdf.__file__).read_text(encoding="utf-8")
    stray = _re.findall(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", source)

    assert not stray, f"{len(stray)} control character(s) in {ingest_pdf.__file__}"


class _Reviews:
    def __init__(self, reviews):
        self.reviews = reviews
        self.calls = 0

    def get_peer_reviews(self, orcid):
        self.calls += 1
        return self.reviews


def _reviewer(conn) -> Person:
    pid = person_store.upsert_person(
        conn, Author(name="Erin Imaginary", idx=0, orcid="0000-0000-0000-0001")
    )
    return profile_store.load_person(conn, pid)


def test_public_reviews_are_stored_with_journal_names(conn, monkeypatch):
    from academia.sources.orcid import PeerReview

    names = {"0885-8969": "IEEE Transactions on Energy Conversion"}
    monkeypatch.setattr(enrich, "_journal_name", lambda issn: names.get(issn, ""))
    person = _reviewer(conn)
    client = _Reviews(
        [
            PeerReview(1, "issn:0885-8969", "2026-05-02", "Web of Science"),
            PeerReview(2, "issn:1234-5678", "2019", "ORCID"),
        ]
    )
    enrich.enrich_reviews(conn, person, source=client)
    check, rows = manuscript_store.review_record(conn, person.person_id)
    assert check["source"] == "orcid"
    assert check["source_url"] == "https://orcid.org/0000-0000-0000-0001"
    assert [(r["journal"], r["completed"]) for r in rows] == [
        ("IEEE Transactions on Energy Conversion", "2026-05-02"),
        ("issn:1234-5678", "2019"),
    ]


def test_reviews_are_unknown_without_a_readable_record(conn):
    person = _reviewer(conn)
    enrich.enrich_reviews(conn, person, source=_Reviews(None))
    assert manuscript_store.review_record(conn, person.person_id) == (None, [])

    nameless = profile_store.load_person(
        conn, person_store.upsert_person(conn, Author(name="No Orcid", idx=0))
    )
    client = _Reviews([])
    enrich.enrich_reviews(conn, nameless, source=client)
    assert client.calls == 0
    assert manuscript_store.review_record(conn, nameless.person_id)[0] is None


def test_an_empty_public_record_is_recorded_as_checked(conn):
    person = _reviewer(conn)
    enrich.enrich_reviews(conn, person, source=_Reviews([]))
    check, rows = manuscript_store.review_record(conn, person.person_id)
    assert check is not None and rows == []

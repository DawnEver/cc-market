"""Tests for academia.referee.lookups: worklists and the editor- or agent-supplied lookups file."""

from __future__ import annotations

import pytest

from academia.core.models import Author
from academia.referee import lookups as lookup_module
from academia.store import person_store, profile_store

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

    items = lookup_module.lookup_worklist([person])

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

    assert lookup_module.lookup_worklist([person], resolved={person_id}) == []


def test_batch_homepages_are_read_from_a_file(tmp_path):
    """An agent resolving 30 candidates should not pass 30 command-line flags."""
    import json

    path = tmp_path / "homepages.json"
    path.write_text(
        json.dumps({"person-1": ["https://a.edu/x"], "person-2": "https://b.edu/y"}),
        encoding="utf-8",
    )

    assert lookup_module.read_homepage_file(path) == {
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

    lookups = lookup_module.read_lookups(path)

    assert lookups.attempts[0].person_id == "person-1"
    assert lookups.attempts[0].outcome == "no_public_data"
    assert lookups.attempts[0].queries == ["Ada Lovelace faculty profile"]
    assert lookups.attempts[1].outcome == "found"
    assert lookups.attempts[1].urls_selected == ["https://example.edu/person-2"]


def test_lookup_coverage_distinguishes_unsearched_from_searched_empty():
    items = [{"person_id": f"person-{index}"} for index in range(5)]
    attempts = [
        lookup_module.LookupAttempt(person_id="person-0", outcome="no_public_data"),
        lookup_module.LookupAttempt(person_id="person-1", outcome="no_public_data"),
    ]

    annotated, summary = lookup_module.annotate_lookup_status(items, attempts, total=5)

    assert summary == {"missing": 5, "resolved": 0, "never_searched": 3}
    assert [item["searched"] for item in annotated] == [True, True, False, False, False]
    assert annotated[0]["last_outcome"] == "no_public_data"
    assert annotated[2]["last_outcome"] == ""


def test_a_malformed_homepage_file_is_a_usage_error(tmp_path):
    from academia.core.errors import UsageError

    path = tmp_path / "bad.json"
    path.write_text('["not", "a", "mapping"]', encoding="utf-8")

    with pytest.raises(UsageError):
        lookup_module.read_homepage_file(path)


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

    lookups = lookup_module.read_lookups(path)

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

    institution, year_from, year_to, source = lookup_module.read_lookups(path).doctorates[
        "person-1"
    ]
    assert (institution, year_from, year_to) == ("Some Uni", 2022, None)
    assert source.endswith("/document/1")


def test_a_doctorate_year_without_a_source_is_refused(tmp_path):
    """Same rule as a rank and an address: the claim travels with its page."""
    import json

    from academia.core.errors import UsageError

    path = tmp_path / "l.json"
    path.write_text(json.dumps({"person-1": {"phd_year": 2015}}), encoding="utf-8")

    with pytest.raises(UsageError, match="doctorate_source"):
        lookup_module.read_lookups(path)


def test_an_implausible_doctorate_year_stops_the_run(tmp_path):
    import json

    from academia.core.errors import UsageError

    path = tmp_path / "l.json"
    path.write_text(
        json.dumps({"person-1": {"phd_year": 15, "doctorate_source": "https://a"}}),
        encoding="utf-8",
    )

    with pytest.raises(UsageError, match="plausible year"):
        lookup_module.read_lookups(path)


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

    name, country, source = lookup_module.read_lookups(path).affiliations["person-1"]
    assert (name, country) == ("University of Sheffield", "GB")
    assert source.startswith("https://sheffield")


def test_an_affiliation_without_a_source_is_refused(tmp_path):
    import json

    from academia.core.errors import UsageError

    path = tmp_path / "l.json"
    path.write_text(json.dumps({"person-1": {"institution": "Somewhere"}}), encoding="utf-8")

    with pytest.raises(UsageError, match="institution_source"):
        lookup_module.read_lookups(path)


def test_a_rank_without_a_source_is_refused(tmp_path):
    """An unsourced claim about someone's job has no place in a dossier."""
    import json

    from academia.core.errors import UsageError

    path = tmp_path / "l.json"
    path.write_text(json.dumps({"person-1": {"rank": "professor"}}), encoding="utf-8")

    with pytest.raises(UsageError, match="rank_source"):
        lookup_module.read_lookups(path)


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
        lookup_module.read_lookups(path)


def test_the_worklist_says_what_each_candidate_is_missing(conn):
    person_id = person_store.upsert_person(conn, Author(name="Ada Gap", idx=0, openalex_id="A8"))
    profile_store.store_institution_for(
        conn, person_id, name="Uni", country_code="GB", is_current=True
    )
    person = profile_store.load_person(conn, person_id)

    items = lookup_module.lookup_worklist([person])

    assert items[0]["needs"] == ["email", "position"]


def test_a_candidate_needing_only_a_position_says_so(conn):
    person_id = person_store.upsert_person(conn, Author(name="Ada Mail", idx=0, openalex_id="A9"))
    person = profile_store.load_person(conn, person_id)

    items = lookup_module.lookup_worklist([person], resolved={person_id})

    assert items[0]["needs"] == ["position"]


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

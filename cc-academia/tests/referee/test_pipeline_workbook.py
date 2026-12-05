"""Pipeline output: second addresses, papers on another machine, imported editorial pages."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import openpyxl
import pytest

from academia.core.models import Author
from academia.referee.workspace import open_workspace
from conftest import FIXTURE_DIR

from .pipeline_stubs import run, stub_paper, through_candidates

pytestmark = pytest.mark.usefixtures("isolated_env")


def test_the_shortlist_shows_a_second_address_when_one_was_found(tmp_path, stub_sources):
    """Both addresses reach the editor, with where each came from.

    Precedence still decides which is offered first, but a candidate who has
    moved has a footnote address and a current staff-page address and only the
    editor can tell which one to write to. Dropping the runner-up from the
    report hides that the choice exists.
    """

    from academia.core import paths
    from academia.store import db, person_store, profile_store

    for argv in (
        (
            "init",
            "--slug",
            "tie-two-addresses",
            "--title",
            "Torque ripple suppression in PMSM drives for traction",
            "--abstract",
            "We propose a torque ripple suppression method for PMSM traction drives.",
            "--keywords",
            "Torque ripple,Electric Motor Design",
            "--journal",
            "tie",
            "--year",
            "2026",
            "--authors",
            "Alice Author|Tsinghua University|CN",
        ),
        ("profile", "--slug", "tie-two-addresses"),
        ("profile", "--slug", "tie-two-addresses", "--approve"),
        ("search", "--slug", "tie-two-addresses"),
        ("candidates", "--slug", "tie-two-addresses"),
        ("coi", "--slug", "tie-two-addresses"),
    ):
        assert run(*argv) == 0

    workspace = open_workspace("tie-two-addresses")
    rows = workspace.read_jsonl(workspace.candidate_dir / "candidates.jsonl")
    person_id = rows[0]["person_id"]

    connection = db.connect(paths.database_path())
    person_store.record_email(
        connection,
        person_id,
        "old.address@previous.edu.example",
        source="published_corresponding",
        source_url="https://doi.example/paper",
        confidence=0.95,
    )
    person_store.record_email(
        connection,
        person_id,
        "current.address@now.edu.example",
        source="institutional_profile",
        source_url="https://now.edu.example/staff/x",
        confidence=0.9,
    )
    profile_store.store_institution_for(
        connection,
        person_id,
        name="Now University",
        country_code="GB",
        is_current=True,
        source="agent_lookup",
        source_url="https://now.edu.example/staff/x",
    )
    connection.commit()
    connection.close()

    # What enrich would have written: the address that won on precedence.
    workspace.write_jsonl(
        workspace.audit_dir / "enrichment.jsonl",
        [
            {
                "person_id": person_id,
                "name": rows[0].get("name", ""),
                "email": {
                    "email": "old.address@previous.edu.example",
                    "source": "published_corresponding",
                    "source_url": "https://doi.example/paper",
                    "confidence": 0.95,
                },
            }
        ],
    )

    assert run("report", "--slug", "tie-two-addresses") == 0

    csv_path = workspace.shortlist_dir / "shortlist.csv"
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        exported = {row["person_id"]: row for row in csv.DictReader(handle)}

    row = exported[person_id]
    assert row["email"] == "old.address@previous.edu.example"
    assert row["email_alternate"] == "current.address@now.edu.example"
    assert row["email_alternate_source"] == "institutional_profile"
    assert row["email_alternate_source_url"] == "https://now.edu.example/staff/x"
    assert row["email_affiliation_domain"] == "mismatch"

    emails = json.loads(row["emails_json"])
    assert {item["email"] for item in emails} == {
        "old.address@previous.edu.example",
        "current.address@now.edu.example",
    }
    assert {item["affiliation_domain"] for item in emails} == {"match", "mismatch"}
    assert not (workspace.shortlist_dir / "emails.csv").exists()


def test_candidates_says_so_when_the_papers_are_on_the_other_machine(
    tmp_path, stub_sources, capsys
):
    """Zero candidates from 277 stored papers is a broken machine, not a result.

    ``search`` writes papers to the workspace, which syncs, and to the database,
    which does not. On the second machine ``run_state.json`` says search is done
    while the papers table is empty, so ``candidates`` scores nothing and
    cheerfully reports no candidates — indistinguishable from a search that
    genuinely found nobody. It has to name the cause and the cure instead.
    """
    import sqlite3

    from academia.core import paths

    for argv in (
        (
            "init",
            "--slug",
            "tie-no-papers",
            "--title",
            "Torque ripple suppression in PMSM drives for traction",
            "--abstract",
            "We propose a torque ripple suppression method for PMSM traction drives.",
            "--keywords",
            "Torque ripple,Electric Motor Design",
            "--journal",
            "tie",
            "--year",
            "2026",
            "--authors",
            "Alice Author|Tsinghua University|CN",
        ),
        ("profile", "--slug", "tie-no-papers"),
        ("profile", "--slug", "tie-no-papers", "--approve"),
        ("search", "--slug", "tie-no-papers"),
    ):
        assert run(*argv) == 0

    # The other machine's database never arrives. Only the workspace does.
    connection = sqlite3.connect(paths.database_path())
    connection.execute("DELETE FROM papers")
    connection.commit()
    connection.close()

    capsys.readouterr()  # discard the earlier stages' output
    assert run("candidates", "--slug", "tie-no-papers") == 0

    warning = capsys.readouterr().err
    assert "no papers" in warning
    assert "academia referee search" in warning


class OwnWorks:
    """OpenAlex as far as fetching a Locator person's own works goes."""

    def find_author_by_orcid(self, orcid):
        from academia.core.models import Person

        if orcid == "0000-0000-0000-0001":
            return Person(person_id="x", display_name="", openalex_id="A-erin")
        return None

    def search_authors(self, name, *, limit=10):
        return []

    def get_author_papers(self, author_id, *, limit=50):
        erin = Author(name="Erin Imaginary", idx=0, position="first", openalex_id="A-erin")
        papers = [
            stub_paper("10.9/e1", "Torque ripple in fictional PMSM drives", [erin]),
            stub_paper("10.9/e2", "Torque ripple suppression, a synthetic study", [erin]),
        ]
        for paper in papers:
            paper.venue_type = "article"
        return papers


def test_an_imported_editorial_page_merges_into_the_workbook(
    tmp_path, stub_sources, capsys, monkeypatch
):
    monkeypatch.setattr("academia.referee.enrich.enrich", lambda conn, person: person)
    monkeypatch.setattr("academia.sources.openalex.OpenAlex", OwnWorks)
    through_candidates()
    page = FIXTURE_DIR / "scholarone_assign_reviewers.html"
    capsys.readouterr()
    assert run("import-scholarone", "--slug", "tie-demo", str(page), "--json") == 0
    imported = json.loads(capsys.readouterr().out)
    assert imported["candidates_added"] == 3
    assert imported["invitees"] == 4

    # Re-running candidates keeps the Locator people, and fetches the works of
    # anyone who arrived without evidence.
    capsys.readouterr()
    run("candidates", "--slug", "tie-demo", "--json")
    stage = json.loads(capsys.readouterr().out)
    assert stage["without_evidence"] == 3
    assert stage["evidence_from_own_works"] == 1
    run("enrich", "--slug", "tie-demo", "--no-email")
    assert run("coi", "--slug", "tie-demo") == 0
    assert run("report", "--slug", "tie-demo", "--json") == 0
    payload = json.loads(capsys.readouterr().out)

    book = openpyxl.load_workbook(payload["deliverable"])
    assert {"decision", "audit", "columns", "reviewer list", "works"} <= set(book.sheetnames)
    decision = book["decision"]
    heading = [cell.value for cell in decision[1]]
    rows = [
        dict(zip(heading, (c.value for c in line), strict=True))
        for line in decision.iter_rows(min_row=2)
    ]
    by_name = {r["Reviewer name"]: r for r in rows}
    assert by_name["Gökhan Çakal"]["Found by (ours, locator or both)"] == "ours"
    assert by_name["Gökhan Çakal"]["Invitation on this manuscript"] == "not yet invited"
    assert by_name["Erin Imaginary"]["Found by (ours, locator or both)"] == "locator"
    # Erin's own works were scored; Frank's could not be fetched, so the
    # relevance rules ask for a check rather than pass him.
    assert by_name["Erin Imaginary"]["Closest works to this manuscript"]
    frank = by_name["Frank Madeup"]
    assert frank["Rule: related journal papers ≥ 3"] == "No evidence"
    assert frank["Recommend as reviewer"] != "Recommend"
    assert by_name["Erin Imaginary"]["Verified reviews in Web of Science (Locator)"] == 80
    assert (
        by_name["Erin Imaginary"]["Check: review record in proportion to output"] == "Check by hand"
    )
    chen = by_name["Chen Placeholder"]
    assert chen["Invitation on this manuscript"] == "returned"
    assert chen["Recommend as reviewer"] == "Already invited"
    assert chen["Why not recommended"] is None

    contacts = Path(payload["invitation_list"]).read_text(encoding="utf-8-sig")
    assert "Chen Placeholder" not in contacts

    reviewers = book["reviewer list"]
    assert [c.value for c in reviewers[1]][:2] == ["Order", "Reviewer"]
    assert reviewers.max_row >= 5

    glossary = [row[1].value for row in book["columns"].iter_rows()]
    assert "Average R-Score (Locator)" in glossary


def test_without_an_import_no_locator_column_appears(tmp_path, stub_sources, capsys, monkeypatch):
    monkeypatch.setattr("academia.referee.enrich.enrich", lambda conn, person: person)
    through_candidates()
    run("enrich", "--slug", "tie-demo", "--no-email")
    run("coi", "--slug", "tie-demo")
    capsys.readouterr()
    run("report", "--slug", "tie-demo", "--json")
    book = openpyxl.load_workbook(json.loads(capsys.readouterr().out)["deliverable"])
    heading = [cell.value for cell in book["decision"][1]]
    assert "Public peer reviews (ORCID)" in heading
    assert not any("Locator" in str(h) for h in heading)
    assert "reviewer list" not in book.sheetnames

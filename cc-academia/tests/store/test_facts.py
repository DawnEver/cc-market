"""Portable facts: the part of the store that has to survive a new machine.

The database is a cache and is deliberately not synced — SQLite in WAL mode and
a file-level syncer corrupt each other silently. What travels instead is the
handful of facts nobody can re-derive, as text, one directory per device so two
machines never write the same path.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from academia.core import paths
from academia.core.models import Author, Education, Institution
from academia.store import db, facts, manuscript_store, person_store, profile_store


@pytest.fixture()
def conn(tmp_path):
    connection = db.connect(tmp_path / "a.db")
    yield connection
    connection.close()


@pytest.fixture()
def other(tmp_path):
    connection = db.connect(tmp_path / "b.db")
    yield connection
    connection.close()


def a_person(connection, *, name="Candidate", orcid="0000-0001-2345-6789") -> str:
    return person_store.upsert_person(
        connection, Author(name=name, idx=0, orcid=orcid, openalex_id="A" + orcid[-4:])
    )


def with_facts(connection, person_id: str) -> None:
    manuscript_store.record_invitation(
        connection, person_id, "ms-1", invited_at="2026-01-01", responded=True, accepted=False
    )
    profile_store.set_stated_rank(
        connection, person_id, "professor", source_url="https://uni.example/staff/x"
    )
    person_store.record_email(
        connection,
        person_id,
        email="x@uni.example",
        source="institutional_profile",
        source_url="https://uni.example/staff/x",
        confidence=0.9,
    )
    profile_store.store_institution_for(
        connection,
        person_id,
        name="University of Somewhere",
        country_code="GB",
        is_current=True,
        source="agent_lookup",
        source_url="https://uni.example/staff/x",
    )
    profile_store.record_profile(
        connection,
        person_id,
        "7001234567",
        source="editor_attestation",
        source_url="https://www.scopus.com/authid/detail.uri?authorId=7001234567",
    )
    built = Institution.build(name="Doctorate Uni")
    profile_store.upsert_institution(connection, built)
    profile_store.record_education(
        connection,
        person_id,
        Education(
            inst_id=built.inst_id,
            institution="Doctorate Uni",
            degree="Ph.D.",
            year_from=2011,
            year_to=2015,
            source="agent_lookup",
            source_url="https://uni.example/staff/x",
        ),
    )


def test_a_second_machine_gains_every_non_derivable_fact(conn, other, tmp_path):
    person_id = a_person(conn)
    with_facts(conn, person_id)

    facts.export(conn, tmp_path / "shared")
    counts, skipped = facts.import_(other, tmp_path / "shared")

    assert skipped == 0
    assert counts == {
        "invitations": 1,
        "ranks": 1,
        "emails": 1,
        "affiliations": 1,
        "education": 1,
        "profiles": 1,
    }

    person = profile_store.load_person(other, person_id)
    assert person is not None
    assert person.rank == "professor"
    assert person.rank_source.endswith("/staff/x")
    assert person.country_code == "GB"
    assert person.phd_year == 2015
    assert person.scopus_id == "7001234567"
    assert person_store.emails_of(other, person_id)[0]["email"] == "x@uni.example"
    assert len(manuscript_store.invitation_history(other, person_id)) == 1


def test_the_database_is_never_part_of_what_travels(conn, tmp_path):
    """Only text goes into the synced folder — no .db, no -wal, no -shm."""
    with_facts(conn, a_person(conn))
    facts.export(conn, tmp_path / "shared")

    written = sorted(p.name for p in (tmp_path / "shared").rglob("*") if p.is_file())
    assert all(name.endswith((".jsonl", ".txt")) for name in written), written


def test_only_verified_affiliations_travel(conn, tmp_path):
    """An OpenAlex affiliation comes back on its own; shipping it is noise."""
    person_id = a_person(conn)
    profile_store.store_institution_for(
        conn,
        person_id,
        name="Guessed University",
        country_code="CN",
        is_current=True,
        source="openalex",
        source_url="https://openalex.org/A1",
    )
    collected = facts.collect(conn)
    assert collected["affiliations"] == []


def test_re_exporting_unchanged_data_does_not_touch_the_files(conn, tmp_path):
    """A folder that churns every run is one the user turns sync off for."""
    with_facts(conn, a_person(conn))
    shared = tmp_path / "shared"
    facts.export(conn, shared)
    before = {p: p.read_bytes() for p in shared.rglob("*.jsonl")}
    mtimes = {p: p.stat().st_mtime_ns for p in before}

    facts.export(conn, shared)

    assert {p: p.read_bytes() for p in shared.rglob("*.jsonl")} == before
    assert {p: p.stat().st_mtime_ns for p in before} == mtimes


def test_importing_twice_changes_nothing_the_second_time(conn, other, tmp_path):
    person_id = a_person(conn)
    with_facts(conn, person_id)
    facts.export(conn, tmp_path / "shared")

    facts.import_(other, tmp_path / "shared")
    facts.import_(other, tmp_path / "shared")

    assert len(manuscript_store.invitation_history(other, person_id)) == 1
    assert len(person_store.emails_of(other, person_id)) == 1


def test_a_conflicted_copy_is_read_rather_than_lost(conn, other, tmp_path):
    """A syncer that hits a real conflict renames; the facts must still merge."""
    person_id = a_person(conn)
    with_facts(conn, person_id)
    shared = tmp_path / "shared"
    facts.export(conn, shared)

    device_dir = next(p for p in shared.iterdir() if p.is_dir())
    conflicted = device_dir / "emails-DESKTOP-2.jsonl"
    record = json.loads((device_dir / "emails.jsonl").read_text(encoding="utf-8").splitlines()[0])
    record["email"] = "second@uni.example"
    conflicted.write_text(json.dumps(record) + "\n", encoding="utf-8")

    facts.import_(other, shared)

    assert {row["email"] for row in person_store.emails_of(other, person_id)} == {
        "x@uni.example",
        "second@uni.example",
    }


def test_a_fact_about_an_unidentifiable_person_is_skipped_not_guessed(other, tmp_path):
    """Attaching an address to a namesake is worse than losing the address."""
    shared = tmp_path / "shared" / "device-a"
    shared.mkdir(parents=True)
    (shared / "emails.jsonl").write_text(
        json.dumps(
            {
                "person_id": "person-nameonly",
                "orcid": "",
                "openalex_id": "",
                "display_name": "Wei Liu",
                "email": "wei@uni.example",
                "source": "institutional_profile",
                "confidence": 0.9,
                "verified_at": "2026-01-01T00:00:00+00:00",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    counts, skipped = facts.import_(other, tmp_path / "shared")

    assert counts["emails"] == 0
    assert skipped == 1


def test_an_import_never_blanks_a_source_url(conn, other, tmp_path):
    """Importing an older export must not undo what this machine already knows."""
    person_id = a_person(conn)
    person_store.record_email(
        conn, person_id, email="x@uni.example", source="orcid_public", source_url="", confidence=0.7
    )
    facts.export(conn, tmp_path / "shared")

    a_person(other)
    person_store.record_email(
        other,
        person_id,
        email="x@uni.example",
        source="institutional_profile",
        source_url="https://uni.example/staff/x",
        confidence=0.9,
    )
    facts.import_(other, tmp_path / "shared")

    row = person_store.emails_of(other, person_id)[0]
    assert row["source_url"] == "https://uni.example/staff/x"
    assert row["confidence"] == 0.9


def test_a_half_written_line_is_skipped_rather_than_fatal(other, tmp_path):
    """A file being synced can be read mid-write; that is not an error."""
    device = tmp_path / "shared" / "device-a"
    device.mkdir(parents=True)
    (device / "ranks.jsonl").write_text('{"person_id": "p", "ra', encoding="utf-8")

    counts, skipped = facts.import_(other, tmp_path / "shared")

    assert counts["ranks"] == 0
    assert skipped == 0


def test_an_empty_shared_folder_is_not_an_error(other, tmp_path):
    counts, skipped = facts.import_(other, tmp_path / "nothing-here")
    assert sum(counts.values()) == 0 and skipped == 0


def test_an_undated_affiliation_is_updated_not_duplicated(conn):
    """SQLite treats every NULL as distinct, so ON CONFLICT cannot see this one.

    Sharing facts between machines turned that into 458k rows for 23 people
    before it was caught: each import re-inserted, each export then carried the
    duplicates back out.
    """
    from academia.core.models import Affiliation

    person_id = a_person(conn)
    profile_store.upsert_institution(conn, Institution.build(name="Somewhere"))
    inst_id = Institution.build(name="Somewhere").inst_id
    for _ in range(5):
        profile_store.record_affiliation(
            conn,
            person_id,
            Affiliation(
                inst_id=inst_id,
                institution="Somewhere",
                is_current=True,
                source="agent_lookup",
                source_url="https://uni.example/staff/x",
            ),
        )

    rows = conn.execute(
        "SELECT count(*) AS n FROM affiliations WHERE person_id = ?", (person_id,)
    ).fetchone()
    assert rows["n"] == 1


def test_repeated_syncs_do_not_grow_the_store(conn, tmp_path):
    """The property that makes automatic sync safe to leave on."""
    person_id = a_person(conn)
    with_facts(conn, person_id)
    shared = tmp_path / "shared"

    sizes = []
    for _ in range(3):
        facts.sync(conn, shared)
        sizes.append(conn.execute("SELECT count(*) AS n FROM affiliations").fetchone()["n"])

    assert len(set(sizes)) == 1


def test_export_never_falls_back_to_the_home_directory(tmp_path, monkeypatch):
    """With export on and no data root above the caller, home is the wrong answer.

    The fallback is what let a test run write its stub people into the
    operator's own facts folder: ``ACADEMIA_FACTS_SYNC`` lives in the shell of
    anyone who syncs their research data, and any process started there inherits
    it. Export is a statement about where the data *belongs*, so with nowhere to
    put it the honest outcome is to refuse rather than to pick the home
    directory, which is neither synced nor expected.
    """
    monkeypatch.setenv(paths.ENV_FACTS_SYNC, "1")
    monkeypatch.delenv(paths.ENV_FACTS_DIR, raising=False)
    monkeypatch.chdir(tmp_path)

    assert paths.export_facts_dir() is None


def test_an_explicit_folder_is_always_honoured(tmp_path, monkeypatch):
    monkeypatch.delenv(paths.ENV_FACTS_SYNC, raising=False)
    monkeypatch.setenv(paths.ENV_FACTS_DIR, str(tmp_path / "shared"))
    assert paths.export_facts_dir() == tmp_path / "shared"


def test_the_resting_place_stays_the_home_directory(tmp_path, monkeypatch):
    """Export off is not an error, it is the default: the facts stay put."""
    monkeypatch.delenv(paths.ENV_FACTS_SYNC, raising=False)
    monkeypatch.delenv(paths.ENV_FACTS_DIR, raising=False)
    assert paths.facts_dir() == Path.home() / paths.FACTS_DIRNAME
    assert paths.export_facts_dir() is None


# ------------------------------------------------------- verified profiles


def test_a_matched_profile_does_not_travel_but_a_stated_one_does(conn, tmp_path):
    """A matched id comes back by re-running the match; a correction does not.

    ``upsert_person`` writes the identifier column on its own, so a profile a
    search settled has no provenance row and stays out of the portable set. Only
    a profile somebody decided travels — which is the whole point of the set.
    """
    matched = person_store.upsert_person(conn, Author(name="Matched", idx=0, scopus_id="111"))
    stated = person_store.upsert_person(
        conn, Author(name="Stated", idx=1, orcid="0000-0002-1825-0097")
    )
    profile_store.record_profile(conn, stated, "222")

    facts.export(conn, tmp_path / "shared")
    written = (tmp_path / "shared" / paths.device_id() / "profiles.jsonl").read_text("utf-8")

    assert json.loads(written.strip())["profile_id"] == "222"
    assert profile_store.load_person(conn, matched).scopus_id == "111"
    assert "111" not in written


def test_a_correction_overrides_a_profile_a_search_had_settled(conn, tmp_path):
    person_id = person_store.upsert_person(conn, Author(name="Person", idx=0, scopus_id="111"))
    profile_store.record_profile(
        conn, person_id, "222", source_url="https://www.scopus.com/authid/222"
    )
    assert profile_store.load_person(conn, person_id).scopus_id == "222"

    facts.export(conn, tmp_path / "shared")
    other = db.connect(tmp_path / "b.db")
    try:
        facts.import_(other, tmp_path / "shared")
        assert profile_store.load_person(other, person_id).scopus_id == "222"
    finally:
        other.close()


def test_a_profile_for_a_system_the_store_cannot_apply_is_skipped(other, tmp_path):
    """Storing it would look like a correction while changing nothing."""
    device = tmp_path / "shared" / "some-device"
    device.mkdir(parents=True)
    (device / "profiles.jsonl").write_text(
        json.dumps(
            {
                "person_id": "person-x",
                "orcid": "0000-0002-1825-0097",
                "openalex_id": "",
                "display_name": "Someone",
                "system": "researchgate",
                "profile_id": "RG-1",
                "source": "editor_attestation",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    counts, skipped = facts.import_(other, tmp_path / "shared")
    assert counts["profiles"] == 0
    assert skipped == 1


def test_a_profile_fact_about_an_unidentifiable_person_is_skipped(other, tmp_path):
    device = tmp_path / "shared" / "some-device"
    device.mkdir(parents=True)
    (device / "profiles.jsonl").write_text(
        json.dumps(
            {
                "person_id": "",
                "orcid": "",
                "openalex_id": "",
                "display_name": "Just A Name",
                "system": "scopus",
                "profile_id": "333",
                "source": "editor_attestation",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    counts, skipped = facts.import_(other, tmp_path / "shared")
    assert counts["profiles"] == 0
    assert skipped == 1


def test_synced_session_merges_in_and_publishes_out(tmp_path, monkeypatch):
    """The facts sync session lives in the store: every referee command opens it."""
    shared = tmp_path / "shared"
    monkeypatch.setattr(paths, "export_facts_dir", lambda: shared)
    monkeypatch.setattr(paths, "device_id", lambda: "here")
    with facts.synced_session(path=tmp_path / "s.db") as connection:
        with_facts(connection, a_person(connection))
    assert (shared / "here").is_dir() and any((shared / "here").iterdir())

    with facts.synced_session(sync=False, path=tmp_path / "t.db") as connection:
        assert connection.execute("SELECT COUNT(*) FROM review_history").fetchone()[0] == 0
    with facts.synced_session(path=tmp_path / "t.db") as connection:
        assert connection.execute("SELECT COUNT(*) FROM review_history").fetchone()[0] == 1


def test_exchange_publishes_merges_or_both(conn, other, tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "device_id", lambda: "a")
    with_facts(conn, a_person(conn))
    published = facts.exchange(conn, tmp_path, merge=False)
    assert sum(published.exported.values()) and not published.imported
    monkeypatch.setattr(paths, "device_id", lambda: "b")
    merged = facts.exchange(other, tmp_path, publish=False)
    assert sum(merged.imported.values()) and not merged.exported
    both = facts.exchange(other, tmp_path)
    assert both.exported and both.directory == str(tmp_path)

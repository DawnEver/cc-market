"""Pipeline refusals: the query-review gate, missing authors, duplicate workspaces, search window."""

from __future__ import annotations

import json

import pytest

from academia.referee.workspace import open_workspace

from .pipeline_stubs import StubSource, run, through_candidates

pytestmark = pytest.mark.usefixtures("isolated_env")


def _init_and_profile(slug):
    run(
        "init",
        "--slug",
        slug,
        "--journal",
        "tie",
        "--title",
        "Torque Ripple In Machines",
        "--abstract",
        "A study of torque ripple.",
        "--keywords",
        "torque ripple,machines",
    )
    run("profile", "--slug", slug)


def test_search_refuses_until_the_queries_have_been_reviewed(tmp_path, stub_sources, capsys):
    """Bad queries mean the right reviewers never enter the pool, and nothing
    downstream can recover them. It is the one step a human has to see."""
    _init_and_profile("gate")

    assert run("search", "--slug", "gate") == 2
    assert "not been reviewed" in capsys.readouterr().err


def test_search_proceeds_once_the_queries_are_approved(tmp_path, stub_sources):
    _init_and_profile("gate2")
    assert run("profile", "--slug", "gate2", "--approve") == 0
    assert run("search", "--slug", "gate2", "--source", "openalex") == 0


def test_editing_the_queries_after_approval_re_arms_the_gate(tmp_path, stub_sources, capsys):
    """Approval binds to what was approved, not to the act of approving."""

    _init_and_profile("gate3")
    run("profile", "--slug", "gate3", "--approve")

    workspace = open_workspace("gate3")
    profile = json.loads(workspace.profile_path.read_text(encoding="utf-8"))
    profile["queries"].append(
        {"query_id": "qX", "expression": '"something else"', "rationale": "added by hand"}
    )
    workspace.profile_path.write_text(json.dumps(profile), encoding="utf-8")

    assert run("search", "--slug", "gate3") == 2
    assert "changed since" in capsys.readouterr().err


def test_coi_refuses_when_no_submitting_authors_are_declared(tmp_path, stub_sources, capsys):
    """Every conflict rule that matters keys off the author list.

    With it empty the engine reports "no detected conflict" for the submitting
    authors themselves — a confident, wrong Clear on exactly the people who must
    never review. Refusing is the only safe answer.
    """
    run("init", "--slug", "noauth", "--journal", "tie", "--title", "A Study Of Things")
    run("profile", "--slug", "noauth")
    run("profile", "--slug", "noauth", "--approve")
    run("search", "--slug", "noauth", "--source", "openalex")
    run("candidates", "--slug", "noauth")

    assert run("coi", "--slug", "noauth") == 2
    assert "submitting author" in capsys.readouterr().err


def test_a_second_workspace_for_the_same_manuscript_is_refused(tmp_path, stub_sources, capsys):
    """One manuscript, one workspace.

    Two workspaces for one submission means two candidate pools, two COI runs
    and two shortlists that can disagree, with nothing to say which is current.
    The manuscript's identity is its title hash, so the collision is detectable
    rather than a matter of naming discipline.
    """
    run("init", "--slug", "first", "--journal", "tie", "--title", "One Paper About Machines")

    assert (
        run("init", "--slug", "second", "--journal", "tie", "--title", "One Paper About Machines")
        == 2
    )
    err = capsys.readouterr().err
    assert "already has a workspace" in err
    assert "first" in err


def test_re_initialising_the_same_slug_is_still_allowed(tmp_path, stub_sources):
    """Re-running init on its own workspace is how a bad extraction is fixed."""
    run("init", "--slug", "again", "--journal", "tie", "--title", "One Paper About Machines")

    assert (
        run("init", "--slug", "again", "--journal", "tie", "--title", "One Paper About Machines")
        == 0
    )


def test_a_refused_init_leaves_no_workspace_behind(tmp_path, stub_sources):
    """Refusing must not half-create the thing it refused to create."""
    from academia.core import paths

    run("init", "--slug", "keeper", "--journal", "tie", "--title", "One Paper About Machines")
    run("init", "--slug", "leftover", "--journal", "tie", "--title", "One Paper About Machines")

    assert not (paths.ongoing_root("reviewer-discovery") / "leftover").exists()


def test_coi_survives_a_workspace_that_arrived_from_another_machine(tmp_path, stub_sources):
    """The workspace syncs; the database deliberately does not.

    ``run_state.json`` records which stages are done, and it travels in the
    synced folder along with the rest of the workspace. The rows those stages
    wrote live in SQLite, which stays on the machine that wrote them because
    WAL mode and a file-level syncer corrupt each other. So on the second
    machine every stage reads as complete while the database is empty, and
    ``coi`` used to die on a foreign key pointing at a manuscript nobody had
    inserted here.

    Each command has to be able to rebuild what it needs from the workspace it
    was handed.
    """
    import sqlite3

    from academia.core import paths

    for argv in (
        (
            "init",
            "--slug",
            "tie-moved",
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
        ("profile", "--slug", "tie-moved"),
        ("profile", "--slug", "tie-moved", "--approve"),
        ("search", "--slug", "tie-moved"),
        ("candidates", "--slug", "tie-moved"),
    ):
        assert run(*argv) == 0

    # The other machine's database never arrives. Only the workspace does.
    connection = sqlite3.connect(paths.database_path())
    connection.execute("DELETE FROM manuscripts")
    connection.commit()
    connection.close()

    assert run("coi", "--slug", "tie-moved") == 0


def test_search_window_years_bounds_the_search(tmp_path, monkeypatch):
    seen = {}

    class Recording(StubSource):
        def search_pages(self, expression, query_id, **kwargs):
            seen.setdefault("year_from", kwargs.get("year_from"))
            return super().search_pages(expression, query_id, **kwargs)

    monkeypatch.setattr("academia.cli.referee.common.sources", lambda names: [Recording()])
    overlay = tmp_path / "config"
    (overlay / "journals").mkdir(parents=True)
    (overlay / "journals" / "tie.toml").write_text(
        'journal = "IEEE Transactions on Industrial Electronics"\n'
        "[retrieval]\nsearch_window_years = 5\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ACADEMIA_CONFIG_DIR", str(overlay))
    monkeypatch.setattr("academia.cli.referee.common.now_year", lambda: 2026)
    through_candidates()
    assert seen["year_from"] == 2022

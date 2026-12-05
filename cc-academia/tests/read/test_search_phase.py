"""The search phase as a researcher meets it: one year range, known papers set aside,
packets sized for a screener, a refused provider that says what to do, and one-time repair."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from academia.core.errors import SourceError, UsageError
from academia.core.models import Paper
from academia.sources.base import PaperSource, SearchPage


class CannedSource(PaperSource):
    request_delay = 0.0

    def __init__(self, name: str, titles: list[tuple[str, str]], error: Exception | None = None):
        self._name, self._titles, self._error = name, titles, error

    @property
    def name(self) -> str:
        return self._name

    def search(self, expression, query_id, *, page=1, per_page=25, **kwargs) -> SearchPage:
        if self._error is not None:
            raise self._error
        rows = self._titles if page == 1 else []
        papers = [
            Paper.build(title=t, source=self._name, doi=d, source_id=str(i))
            for i, (t, d) in enumerate(rows)
        ]
        return SearchPage(self._name, query_id, page, len(rows), papers)


TITLES = [(f"Paper {n}", f"10.1/p{n}") for n in range(5)]


def write_topic(td: Path, brief_extra: str = "") -> Path:
    td.mkdir(parents=True, exist_ok=True)
    (td / "research_brief.toml").write_text(
        f'original_request = "r"\nresearch_objective = "o"\n{brief_extra}', encoding="utf-8"
    )
    (td / "queries.toml").write_text(
        '[[queries]]\nquery_id = "q1"\nexpression = "alpha"\n', encoding="utf-8"
    )
    return td


@pytest.fixture
def sources(monkeypatch):
    import academia.sources as pkg

    def install(name: str, source: PaperSource) -> None:
        monkeypatch.setitem(pkg.SOURCE_FACTORIES, name, lambda: source)

    return install


def run(td: Path, **kwargs: Any) -> dict[str, Any]:
    from academia.read.workflow_search import run_search_phase

    return run_search_phase(td, provider=["canned"], skip_probe=True, **kwargs)


def packet_rows(path: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text("utf-8").splitlines() if line]


# --- packets ---------------------------------------------------------------


def test_the_search_emits_packets_of_the_requested_size(tmp_path, sources):
    sources("canned", CannedSource("canned", TITLES))
    td = write_topic(tmp_path / "t")

    result = run(td, packet_size=2)

    assert [len(packet_rows(p)) for p in result["screening_packets"]] == [2, 2, 1]


def test_packets_are_re_split_without_searching_again(tmp_path, sources):
    from academia.read.workflow_search import repacket

    sources("canned", CannedSource("canned", TITLES))
    td = write_topic(tmp_path / "t")
    run(td, packet_size=2)

    packets = repacket(td, 4)

    assert [len(packet_rows(str(p))) for p in packets] == [4, 1]
    assert sorted(p.name for p in (td / "screening" / "packets").iterdir()) == [
        "packet_001.jsonl",
        "packet_002.jsonl",
    ]


# --- existing references ---------------------------------------------------


def test_papers_the_project_already_cites_are_dropped_by_doi(tmp_path, sources):
    sources("canned", CannedSource("canned", TITLES))
    td = write_topic(tmp_path / "t", '[existing_references]\ndois = ["https://doi.org/10.1/P1"]\n')

    result = run(td)

    assert result["candidates_count"] == 4
    assert result["known_count"] == 1
    screened = {r["title"] for p in result["screening_packets"] for r in packet_rows(p)}
    assert "Paper 1" not in screened
    known = packet_rows(str(td / "search" / "known_references.jsonl"))
    assert known[0]["known_reference"] == "10.1/p1"


def test_a_bibtex_reference_list_marks_by_title_when_asked(tmp_path, sources):
    sources("canned", CannedSource("canned", [("A {LLC} Converter", ""), ("Other", "")]))
    td = write_topic(
        tmp_path / "t",
        '[existing_references]\nbibtex = ["refs.bib"]\naction = "mark"\n',
    )
    (td / "refs.bib").write_text(
        "@article{smith2020,\n  title = {A {LLC} converter},\n  year = 2020\n}\n", encoding="utf-8"
    )

    result = run(td)

    rows = {r["title"]: r for p in result["screening_packets"] for r in packet_rows(p)}
    assert rows["A {LLC} Converter"]["known_reference"] == "smith2020"
    assert "known_reference" not in rows["Other"]


def test_a_missing_bibtex_file_names_the_brief_field(tmp_path, sources):
    sources("canned", CannedSource("canned", TITLES))
    td = write_topic(tmp_path / "t", '[existing_references]\nbibtex = ["nowhere.bib"]\n')

    with pytest.raises(UsageError, match=r"existing_references.bibtex"):
        run(td)


def test_bibtex_entries_read_braced_quoted_and_bare_values():
    from academia.documents.bibtex import bibtex_entries

    text = (
        '@comment{skip}\n@inproceedings{k1, title = "Quoted, title", doi = {10.1/X},\n'
        "  year = 2021}\n@article{k2,title={Nested {B}races}}\n"
    )

    entries = bibtex_entries(text)

    assert [(e["key"], e.get("title"), e.get("doi")) for e in entries] == [
        ("k1", "Quoted, title", "10.1/X"),
        ("k2", "Nested {B}races", None),
    ]


# --- a refused provider teaches --------------------------------------------


def test_a_rate_limited_provider_names_its_key_and_the_retry(tmp_path, sources, monkeypatch):
    from academia.sources.semantic_scholar import SemanticScholar

    monkeypatch.delenv("S2_API_KEY", raising=False)
    refused = SemanticScholar()
    refused.search = lambda *a, **k: (_ for _ in ()).throw(  # type: ignore[method-assign]
        SourceError("http_429", "semantic_scholar", {"status": 429}, remedy="retry later")
    )
    refused.request_delay = 0.0
    sources("canned", refused)
    td = write_topic(tmp_path / "t")

    from academia.read.workflow_search import run_search_phase

    result = run_search_phase(td, provider=["canned"])

    (failure,) = result["failures"]
    assert "S2_API_KEY" in failure["remedy"]
    assert "--delay" in failure["remedy"]


def test_the_delay_option_is_a_floor_on_each_providers_gap(tmp_path, sources):
    from academia.read.workflow_search import _providers

    sources("canned", CannedSource("canned", TITLES))

    (source,) = _providers(tmp_path, ["canned"], 4.0)

    assert source.request_delay == 4.0


# --- schemas: one definition, retired fields repaired once -----------------


def test_init_writes_files_that_load_and_a_brief_that_says_what_is_missing(tmp_path, monkeypatch):
    from academia.read import workspace
    from academia.read.brief import load_brief

    monkeypatch.setattr(workspace, "ongoing_root", lambda kind: tmp_path / kind)
    td, _ = workspace.create_workspace("LLC Converters", language="zh-CN")

    assert workspace.load_workspace(td).output.language == "zh-CN"
    with pytest.raises(UsageError, match="research_objective must not be empty"):
        load_brief(td)


def test_repair_moves_retired_constraints_into_the_brief_once(tmp_path):
    from academia.read.brief import load_brief
    from academia.read.repair import migrate_files
    from academia.read.workspace import load_workspace

    td = write_topic(
        tmp_path / "t",
        '[approval]\napproved = true\nresearch_scope_sha256 = "x"\n'
        "[constraints]\nyear_from = 2010\n",
    )
    (td / "queries.toml").write_text(
        'brief_ref = { path = "research_brief.toml" }\n[approval]\napproved = true\n'
        '[constraints]\nyear_to = 2020\n[[queries]]\nquery_id = "q1"\nexpression = "a"\n',
        encoding="utf-8",
    )
    (td / "workspace.toml").write_text(
        'workspace_id = "t"\nname = "T"\npdf_store = ""\n[defaults]\nyear_from = 2018\n'
        'content_types = ["Journals"]\n',
        encoding="utf-8",
    )
    with pytest.raises(UsageError) as raised:
        load_workspace(td)
    assert "academia read repair --topic t" in raised.value.remedy

    actions = migrate_files(td)

    constraints = load_brief(td).constraints
    assert (constraints.year_from, constraints.year_to) == (2010, 2020)
    assert constraints.content_types == ["Journals"]
    assert load_workspace(td).workspace_id == "t"
    assert any("removed retired field approval" in a for a in actions)
    assert migrate_files(td) == []


# --- output encoding -------------------------------------------------------


def test_cli_output_survives_a_gbk_console(tmp_path, monkeypatch):
    """A Windows console in code page 936 cannot encode most typographic characters."""
    from academia.cli import dispatch
    from academia.read import workspace

    monkeypatch.setattr(workspace, "ongoing_root", lambda kind: tmp_path / kind)
    raw = io.BytesIO()
    monkeypatch.setattr(dispatch.sys, "stdout", io.TextIOWrapper(raw, encoding="gbk"))

    assert dispatch.main(["read", "init", "Wärme ✓ — topic"]) == 0
    dispatch.sys.stdout.flush()
    assert "Wärme ✓ — topic" in raw.getvalue().decode("utf-8")

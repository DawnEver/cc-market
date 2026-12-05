"""Stub search sources and CLI drivers shared by the referee pipeline end-to-end tests."""

from __future__ import annotations

from academia.cli import dispatch
from academia.core.models import Author, Paper
from academia.sources.base import SearchPage


class StubSource:
    """A source returning a fixed corpus: one clear expert, one co-author."""

    name = "openalex"
    request_delay = 0.0
    max_retries = 1

    def __init__(self):
        self.calls = 0

    def adapt_expression(self, expression):
        return expression

    def search_pages(self, expression, query_id, *, max_pages=1, per_page=25, **kwargs):
        self.calls += 1
        if self.calls > 1:
            return [SearchPage(self.name, query_id, 1, 0, [])]
        return [SearchPage(self.name, query_id, 1, len(corpus()), corpus())]


def stub_paper(doi, title, authors, year=2025):
    paper = Paper.build(
        title=title,
        source="openalex",
        doi=doi,
        abstract="Torque ripple suppression for permanent magnet synchronous motor drives.",
        year=year,
        venue="IEEE TIE",
    )
    paper.authors = authors
    paper.terms = [("Torque ripple", "keyword", 0.9), ("Electric Motor Design", "topic", 0.8)]
    return paper


def corpus():
    expert = Author(name="Gökhan Çakal", idx=0, position="first", openalex_id="A-expert")
    junior = Author(name="Ravi Junior", idx=1, position="last", openalex_id="A-junior")
    submitter = Author(name="Alice Author", idx=0, position="first", openalex_id="A-alice")
    collaborator = Author(name="Bob Collaborator", idx=1, position="last", openalex_id="A-bob")
    return [
        stub_paper("10.1109/a", "Torque ripple suppression in PMSM drives", [expert, junior]),
        stub_paper("10.1109/b", "Torque ripple analysis for traction motors", [expert]),
        stub_paper(
            "10.1109/c", "Torque ripple and recent joint work", [submitter, collaborator], year=2024
        ),
    ]


def run(*argv) -> int:
    return dispatch.main(["referee", *argv])


def through_candidates(slug="tie-demo"):
    run(
        "init",
        "--slug",
        slug,
        "--title",
        "Torque ripple suppression in PMSM drives",
        "--abstract",
        "Torque ripple suppression for PMSM traction drives.",
        "--keywords",
        "Torque ripple",
        "--journal",
        "tie",
        "--year",
        "2026",
        "--authors",
        "Alice Author|Tsinghua University|CN",
    )
    run("profile", "--slug", slug)
    run("profile", "--slug", slug, "--approve")
    run("search", "--slug", slug)
    run("candidates", "--slug", slug)

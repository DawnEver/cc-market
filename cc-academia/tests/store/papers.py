"""A buildable paper for store tests."""

from __future__ import annotations

from academia.core.models import Paper


def make_paper(**overrides):
    defaults = dict(
        title="Torque ripple suppression in PMSM drives",
        source="openalex",
        doi="10.1109/TIE.2024.0001",
        abstract="A method for suppressing torque ripple.",
        year=2024,
        venue="IEEE TIE",
    )
    defaults.update(overrides)
    authors = defaults.pop("authors", None)
    paper = Paper.build(**defaults)
    if authors is not None:
        paper.authors = authors
    return paper

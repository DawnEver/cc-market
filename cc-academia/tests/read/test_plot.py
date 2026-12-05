"""Literature plots take their style from the figure library."""

from __future__ import annotations

import pytest

from conftest import extra

pytest.importorskip(**extra("plot"))


def test_year_plot_uses_the_figure_library_style(tmp_path):
    import matplotlib.pyplot as plt

    from academia.figure import load_dimensions
    from academia.read.models import Candidate
    from academia.read.plot import plot_year_distribution

    candidates = [
        Candidate.from_dict(
            {"candidate_id": "a", "title": "A", "publication_year": 2020, "source_provider": "x"}
        )
    ]
    plot_year_distribution(candidates, tmp_path / "y.png")

    assert (tmp_path / "y.png").stat().st_size > 0
    assert plt.rcParams["font.size"] == float(load_dimensions()["figure.font-size-pt"])

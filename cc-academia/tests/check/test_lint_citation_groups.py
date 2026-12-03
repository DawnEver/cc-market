"""lint-prose citation.one-group: a sentence carries one citation group, at the end of its claim.
Sentences are synthetic."""

from __future__ import annotations

from academia.check.prose import lint

RULE = "citation.one-group"


def _hits(src: str, file: str) -> list[dict]:
    return [h for h in lint(src, file) if h["rule"] == RULE]


def test_progressive_chain_markdown_warns():
    h = _hits(
        "Flux observers have been proposed [1], and these methods have been extended to sensorless drives [2].\n",
        "a.md",
    )
    assert [x["severity"] for x in h] == ["warn"]
    assert "one synthesized claim" in h[0]["message"]


def test_catalogue_latex_warns():
    src = (
        r"Author A models the loss~\cite{a}, author B measures the loss~\cite{b,c}, "
        r"and author C optimises the loss~\cite{d}."
        "\n"
    )
    assert [x["severity"] for x in _hits(src, "a.tex")] == ["warn"]


def test_one_end_group_is_clean():
    assert not _hits(
        "Flux observers have been extended to sensorless drives [1], [2]–[4].\n", "a.md"
    )
    assert not _hits(
        r"Flux observers have been extended to sensorless drives~\cite{a}, \cite{b}." "\n", "a.tex"
    )


def test_parallel_both_and_is_info():
    """Coordinate same-kind claims ("both A [1] and B [2]", "respectively") are left to the reviewer as info."""
    h = _hits("This holds for both induction machines [1] and synchronous machines [2].\n", "a.md")
    assert [x["severity"] for x in h] == ["info"]

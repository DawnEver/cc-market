"""documents.sentences.split: the one format-neutral sentence splitter tex and markdown share."""

from academia.documents.sentences import PROTECT, split


def test_split_returns_offsets_and_pieces():
    text = "First claim holds. Second one too! Third? yes."
    assert split(text) == [(0, "First claim holds."), (19, "Second one too!"), (35, "Third? yes.")]


def test_split_before_command_or_protected_span():
    assert [p for _, p in split(r"Done. \cite{a} works.")] == ["Done.", r"\cite{a} works."]
    assert [p for _, p in split(f"Done. {PROTECT}0 is small.")] == [
        "Done.",
        f"{PROTECT}0 is small.",
    ]


def test_no_split_before_lowercase():
    assert split("e.g. this stays") == [(0, "e.g. this stays")]

"""lint-prose mechanics: semantic line breaks, caption openings and unit spacing."""

from __future__ import annotations

from .prose_configs import FULL, has, hits


def test_mech_unit_spacing_degree_space_thin_space_and_option_values_ignored():
    assert has(
        "The angle moves from 12.5$^\\circ$ to 30.0 $^\\circ$ in this case here.\n",
        "mech.unit-spacing",
    )
    assert has("The pump delivers 75 kW at the rated point of the drive.\n", "mech.unit-spacing")
    assert has("The pump delivers 75kW at the rated point of the drive.\n", "mech.unit-spacing")
    assert not has(
        "The pump delivers 75\\,kW at 30$^\\circ$ and 3\\,\\% of the loss here.\n",
        "mech.unit-spacing",
    )
    assert not has("\\includegraphics[height=2.6cm]{a.jpg}\n", "mech.unit-spacing")


def test_ieee_caption_opening_and_caption_scope_vocabulary():
    def fig(c):
        return f"\\begin{{figure}}\n\\caption{{{c}}}\n\\end{{figure}}\n"

    assert has(fig("The measured noise versus speed."), "ieee.caption-opening", FULL)
    assert not has(fig("Measured noise versus speed."), "ieee.caption-opening", FULL)
    assert has(fig("Current density in the end ring."), "terms.one-canonical", FULL)
    assert not has(
        "The current density in the end ring rises with the slip here.\n",
        "terms.one-canonical",
        FULL,
    ), "caption-only term"


def test_semantic_line_breaks_two_sentences_on_one_line_is_info():
    h = next(
        x
        for x in hits("The noise rises with speed here. The torque falls with speed here.\n")
        if x["rule"] == "mech.semantic-line-breaks"
    )
    assert h["severity"] == "info"
    assert not has(
        "The noise rises with speed here.\nThe torque falls with speed here.\n",
        "mech.semantic-line-breaks",
    )

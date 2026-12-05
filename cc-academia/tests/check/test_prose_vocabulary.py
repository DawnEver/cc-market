"""lint-prose vocabulary classes (forbidden, caution, canonical, hyphenate, collocation, phrase)."""

from __future__ import annotations

from academia.knowledge.resolve import resolve
from knowledge_tree import tsv

from .prose_configs import COMMON, FULL, has, hits, project


def test_forbidden_fixed_phrase_misuse_is_an_error():
    h = next(
        x
        for x in hits("The skew is studied with regards to its influence on the noise.\n")
        if x["rule"] == "mech.fixed-phrase"
    )
    assert h["severity"] == "error"
    assert "with regard to" in h["message"]
    assert not has(
        "The skew is studied with regard to its influence on the noise.\n", "mech.fixed-phrase"
    )


def test_caution_nested_clause_and_contrast_join_warn_plain_sentences_do_not():
    assert has(
        "The model is a network in which the heat flows freely.\n", "sentence.no-nested-clause"
    )
    assert has(
        "The noise rises at low speed, but it falls at high speed.\n", "sentence.no-contrast-join"
    )
    assert not has(
        "The noise rises at low speed. In contrast, it falls at high speed.\n",
        "sentence.no-contrast-join",
    )
    assert has(
        "The noise rises at low speed, yet it falls at high speed.\n", "sentence.no-contrast-join"
    )
    assert not has("The noise has not yet been measured.\n", "sentence.no-contrast-join")


def test_canonical_project_and_venue_terms_suggest_the_replacement():
    h = next(
        x
        for x in hits("The cogging torque rises with the slot opening of the stator.\n", FULL)
        if x["rule"] == "terms.one-canonical"
    )
    assert "detent" in h["message"]
    assert not has(
        "The cogging torque rises with the slot opening of the stator.\n", "terms.one-canonical"
    )
    h = next(
        x
        for x in hits("The pump runs at 1500 rpm in the examined load case.\n", FULL)
        if x["rule"] == "ieee.units"
    )
    assert "r/min" in h["message"]


def test_hyphenate_compound_modifiers_before_a_noun_not_as_a_noun_phrase():
    h = hits("The heavy duty crane has high frequency vibration modes in its frame.\n")
    assert [x["message"].split('"')[1] for x in h if x["rule"] == "mech.compound-hyphen"] == [
        "heavy duty",
        "high frequency",
    ]
    assert not has(
        "The noise rises at high frequency and at low load in the crane.\n", "mech.compound-hyphen"
    )
    h = next(
        x
        for x in hits("The PWM induced currents rise with the switching frequency of the drive.\n")
        if x["rule"] == "mech.compound-hyphen"
    )
    assert "PWM-induced" in h["message"]
    assert not has(
        "The PWM-induced currents rise with the switching frequency of the drive.\n",
        "mech.compound-hyphen",
    )


def test_allocation_wording_is_project_vocabulary_not_common():
    """User review 2026-11-23 P2-G4: allocation/distribution is one paper's term, so a project declares it."""
    s = "The heat is split between the two cooling channels of the housing.\n"
    assert not [x for x in hits(s) if "allocation" in x["message"]], "common no longer carries it"
    assert "wording.allocation-distribution" not in COMMON.rules
    d = project(
        [],
        {
            ".academia/vocabulary.tsv": tsv(
                [
                    ["term", "class", "replace", "when", "why", "source", "scope"],
                    [
                        "/\\b(split|splits|splitting)\\b/i",
                        "caution",
                        "allocation, distribution",
                        "dividing a quantity among parts",
                        "terms.one-canonical: project ruling",
                        "project",
                        "all",
                    ],
                ]
            )
        },
    )
    h = [x for x in hits(s, resolve(d)) if x["rule"] == "terms.one-canonical"]
    assert h and h[0]["severity"] == "warn" and "allocation, distribution" in h[0]["message"]


def test_collocation_wrong_preposition_flagged_right_one_passes():
    assert has(
        "The rotor is comprised of laminations and a cast cage winding.\n", "mech.fixed-phrase"
    )
    assert not has(
        "The rotor is composed of laminations and a cast cage winding.\n", "mech.fixed-phrase"
    )


def test_phrase_recommended_patterns_are_never_flagged():
    src = (
        "First, the rotor skew might lower the detent torque, which is 0.8\\,N.m in this case.\n"
        "Second, the skew moves the optimal slot opening towards noise minimisation.\n"
        "Therefore, accurate noise prediction becomes more pressing for compact pump motors.\n"
        "The distribution of slot harmonics would therefore influence the noise in the frame and the feet.\n"
        "In this paper, both angles are investigated with regard to their influence on the radial forces.\n"
    )
    r = [h for h in hits(src, FULL) if h["severity"] != "info"]
    assert [f"{h['rule']}: {h['message']}" for h in r] == []


def test_structure_preview_section_by_section_is_flagged_scope_statement_is_not():
    """User review 2026-11-23 C7."""
    for s in [
        "Section III describes the thermal model and Section IV discusses the results.",
        "The rest of this paper is organised as follows in four parts.",
        "The loss components are separated as discussed below for each frequency.",
    ]:
        assert has(f"\\section{{Model}}\n{s}\n", "structure.no-structure-preview"), s
    assert not has(
        "\\section{Model}\nIn this paper, the bearing currents of the pump motor are investigated at two cable lengths.\n",
        "structure.no-structure-preview",
    )
    assert not has(
        "\\section{Introduction}\nSection III describes the thermal model of the pump motor.\n",
        "structure.no-structure-preview",
    ), "the roadmap lives in the introduction (introduction.roadmap)"


def test_definition_site_of_replacement_is_not_flagged():
    src = "Dual three-phase machine (DTP) drives are common.\nThe dual three-phase machine runs hot.\n"
    got = [h for h in hits(src, FULL) if "DTP" in h["message"]]
    assert [h["line"] for h in got] == [2]


def test_empty_announcement_warns_content_sentences_do_not():
    rid = "sentence.no-empty-announcement"
    assert has("The state of the art is reviewed.\n", rid)
    assert has("The state of the art is reviewed, including aluminium windings.\n", rid)
    assert has("Their applications in aerospace are briefly discussed.\n", rid)
    assert not has("The tool is then introduced to handle connection constraints.\n", rid)
    assert not has("Insulation is verified by surge and hipot tests.\n", rid)
    assert not has("The state of the art now includes aluminium windings.\n", rid)


def test_adjective_before_an_established_noun_compound_is_not_hyphenated():
    """User ruling 2026-12-03: "high power density" -- the adjective modifies the compound "power density"."""
    rid = "mech.compound-hyphen"
    for head in ("power density", "torque density", "current density", "flux density"):
        s = f"Traction motors need high {head} over the whole duty cycle.\n"
        assert not has(s, rid), head
    assert has("The high power converter feeds the traction motor of the bus.\n", rid)


def test_main_contributions_caution_only_when_the_venue_has_no_contribution_list():
    src = "\section{Introduction}\nThe main contributions are: a coupled model and a test rig.\n"
    assert has(src, "argument.no-announced-novelty")
    tte = resolve(project([["venue", "tte"]]))
    assert tte.dimensions["introduction.contribution-list"]["value"] == "numbered"
    assert not has(src, "argument.no-announced-novelty", tte)

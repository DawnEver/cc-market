"""lint-prose sentence checks and the dimensions that drive them, positive and negative."""

from __future__ import annotations

import copy
import re

from .prose_configs import COMMON, FULL, PRESET, has, hits, ids


def test_grammar_subject_verb_comma():
    assert has(
        "In the examined cases, the thermal network, is used to estimate the winding hot spot.\n",
        "grammar.subject-verb-comma",
    )
    assert not has(
        "In the examined cases, the thermal network is used to estimate the winding hot spot.\n",
        "grammar.subject-verb-comma",
    )
    assert not has(
        "The network, which the authors proposed, is used to estimate the winding hot spot.\n",
        "grammar.subject-verb-comma",
    )


def test_grammar_compound_subject_agreement():
    assert has(
        "Skew and rotor shaping widely applied to pump motors reduces the cogging torque.\n",
        "grammar.compound-subject-agreement",
    )
    assert not has(
        "Skew and rotor shaping widely applied to pump motors reduce the cogging torque.\n",
        "grammar.compound-subject-agreement",
    )
    assert not has(
        "First, the skew for these motors moves most of the harmonic into the stator and increases the noise.\n",
        "grammar.compound-subject-agreement",
    )


def test_mech_no_slash_list_units_like_r_per_min_pass():
    assert has(
        "The vibration adds frame/foot/bearing noise to the pump in this case.\n",
        "mech.no-slash-list",
    )
    assert not has(
        "The pump runs at 1500\\,r/min with frame, foot and bearing noise here.\n",
        "mech.no-slash-list",
    )


def test_relative_clause_follows_the_dimension():
    tail = "The noise rises with the slot opening, which excites the frame mode.\n"
    restrictive = "Motors that stay quiet over the duty cycle are increasingly required.\n"
    rid = "sentence.relative-clause"
    assert has(tail, rid) and has(restrictive, rid), "default forbid flags both"
    assert not has(tail, rid, PRESET) and has(restrictive, rid, PRESET), "nonrestrictive-only"
    allow = copy.deepcopy(PRESET)
    allow.dimensions[rid]["value"] = "allow"
    assert not has(tail, rid, allow) and not has(restrictive, rid, allow)


def test_semicolon_chain_is_flagged_outside_maths():
    rid = "sentence.no-semicolon-chain"
    assert has("The rotor heats; the stator cools; the frame rings.\n", rid)
    assert not has("The set $\\{a; b\\}$ holds two values for the rotor here.\n", rid)


def test_sentence_max_words_and_short_run_use_the_dimensions():
    long = "The " + " ".join(["noise"] * 36) + " rises.\n"
    assert has(long, "sentence.max-words", PRESET)
    assert not has(long, "sentence.max-words"), "38 by default"
    # F1: this author's value is 35; a 36-word sentence flags, a 35-word one does not.
    assert PRESET.dimensions["sentence.max-words"]["value"] == "35"
    assert COMMON.dimensions["sentence.max-words"]["value"] == "38"
    assert has("The " + " ".join(["noise"] * 34) + " rises.\n", "sentence.max-words", PRESET)
    assert not has("The " + " ".join(["noise"] * 33) + " rises.\n", "sentence.max-words", PRESET)
    assert has("These trends reverse. The noise falls.\n", "sentence.short-run")
    assert not has(
        "These trends reverse with the rotor skew angle of the motor. The noise falls.\n",
        "sentence.short-run",
    )


def test_sentence_opener_variety_connectives_do_not_count():
    assert has(
        "Under load, the frame noise rises by a clear margin.\nIn the steady state, the bearing loss changes little.\n",
        "sentence.opener-variety",
    )
    assert not has(
        "Under load, the frame noise rises by a clear margin.\nAs a result, the bearing loss changes little.\n",
        "sentence.opener-variety",
    )
    # C4: common recommends no contrast connective; "In contrast" is the author's own connective.
    two = "Under load, the frame noise rises by a clear margin.\nIn contrast, the bearing loss changes little.\n"
    assert has(two, "sentence.opener-variety")
    assert not has(two, "sentence.opener-variety", PRESET)
    assert not has(
        "First, the frame noise rises by a clear margin.\nSecond, the bearing loss changes little.\n",
        "sentence.opener-variety",
    )


def test_pronoun_run_technical_verbs_human_action_and_novelty():
    assert has(
        "Its noise rises with the speed here.\nIts torque falls with the speed here.\n",
        "sentence.no-pronoun-run",
    )
    assert has(
        "The rotor sees a much larger airgap in the axial direction here.\n",
        "wording.technical-verbs",
    )
    assert has(
        "Motors pursuing higher efficiency are increasingly common in pumps.\n",
        "wording.technical-verbs",
    )
    assert has(
        "Its novelty is the coupled model of the pump and the motor.\n",
        "argument.no-announced-novelty",
    )


def test_style_self_reference_other_document_names_in_subject_position():
    assert has("This digest analyses the radial forces of the pump motor.\n", "self-reference")
    assert not has("This paper analyses the radial forces of the pump motor.\n", "self-reference")
    assert not has(
        "In this digest, both angles are investigated for their influence on the noise.\n",
        "self-reference",
    )


def test_style_self_reference_either_allows_this_paper_or_the_format_name_only():
    """User review 2026-11-23 C6: the author's value is either."""
    assert PRESET.dimensions["self-reference"]["value"] == "either"
    for ok in ["This paper", "This digest"]:
        assert not has(
            f"{ok} analyses the radial forces of the pump motor.\n", "self-reference", PRESET
        ), ok
    for other in ["This work", "This study"]:
        h = [
            x
            for x in hits(f"{other} analyses the radial forces of the pump motor.\n", PRESET)
            if x["rule"] == "self-reference"
        ]
        assert h and '"This paper"' in h[0]["message"] and "either" in h[0]["message"], other


def test_conclusion_tense_only_in_the_conclusion_when_the_author_chose_present_perfect():
    body = "This paper analysed the radial forces of the skewed pump motor.\n"
    assert has(f"\\section{{Conclusion}}\n{body}", "conclusion.tense", PRESET)
    assert not has(f"\\section{{Results}}\n{body}", "conclusion.tense", PRESET)
    assert not has(
        "\\section{Conclusion}\nThis paper has analysed the radial forces of the motor.\n",
        "conclusion.tense",
        PRESET,
    )
    assert not has(f"\\section{{Conclusion}}\n{body}", "conclusion.tense"), "default any"


def test_connective_avoid_words_flag_under_no_contrast_join_hardly_cautioned():
    rid = "sentence.no-contrast-join"
    however = "However, the noise rises with the slot opening of the stator.\n"
    assert has(however, rid, PRESET)
    assert has(
        "The frame noise rises with the load, whereas the bearing noise falls.\n", rid, PRESET
    )
    assert has(
        "The bearing loss hardly changes with the rotor skew angle.\n",
        "data.quantify-claims",
    )
    assert not has(however, rid), "connective.avoid defaults to none"


def test_connective_avoid_hit_names_the_contrast_connective():
    """User ruling 2026-12-03: the avoided contrast connectives are replaced by "meanwhile"."""
    assert PRESET.dimensions["connective.contrast"]["value"] == "meanwhile"
    h = next(
        x
        for x in hits("However, the noise rises with the slot opening of the stator.\n", PRESET)
        if x["rule"] == "sentence.no-contrast-join"
    )
    assert "use 'meanwhile'" in h["message"]
    assert not has(
        "The rotor loss rises with speed in the examined case.\n"
        "Meanwhile, the stator loss falls with speed.\n",
        "sentence.opener-variety",
        PRESET,
    ), "the named connective carries the link and is not a decorative opener"


def test_stub_after_long_sentence_is_flagged_with_cause_and_fix():
    """User ruling 2026-12-03: never leave a terse stub after a long sentence."""
    rid = "sentence.no-stub-after-long"
    long = "The " + " ".join(["winding"] * 31) + " carries current."
    h = [x for x in hits(f"{long} The end conductors add loss.\n") if x["rule"] == rid]
    assert h and "rewrite" in h[0]["message"]
    assert not has(f"{long}\n\nThe end conductors add loss.\n", rid), (
        "a new paragraph is not a stub"
    )
    assert not has(f"{long} The " + " ".join(["loss"] * 12) + " rises.\n", rid)
    m = next(
        x
        for x in hits("The " + " ".join(["noise"] * 40) + " rises.\n")
        if x["rule"] == "sentence.max-words"
    )
    assert "rewrite" in m["message"] and "stub" in m["message"]


def test_stub_after_long_is_a_reviewer_criterion():
    assert "review.no-stub-after-long" in COMMON.criteria


def test_restrictive_that_identifying_the_noun_is_info_under_nonrestrictive_only():
    """User ruling 2026-12-03: an identifying "that" clause is acceptable; flagged at info only."""
    s = "Traction motors that combine high power density with low loss are required.\n"
    h = [x for x in hits(s, PRESET) if x["rule"] == "sentence.relative-clause"]
    assert h and all(x["severity"] == "info" for x in h)
    assert any(
        x["severity"] != "info" for x in hits(s) if x["rule"] == "sentence.relative-clause"
    ), "forbid keeps it"


def test_sentence_initial_although_is_not_a_contrast_join():
    rid = "sentence.no-contrast-join"
    assert not has(
        "The frame noise is low. Although the load rises, the bearing noise stays flat.\n", rid
    ), "user ruling 2026-12-03"
    assert has("The bearing noise stays flat although the load rises.\n", rid)
    assert has("The load rises. While it rises, the bearing noise stays flat.\n", rid)


def test_sentence_initial_although_passes_every_connective_and_opener_check():
    """M15: "Although X, Y." is the recommended contrast form; no connective or opener check flags it."""
    src = (
        "The stator noise is measured at rated load.\n"
        "Although the frame noise rises with the load, the bearing noise stays below 40 dB.\n"
        "The rotor loss is measured at the same point.\n"
    )
    checks = {"sentence.no-contrast-join", "sentence.opener-variety"}
    for cfg in (COMMON, PRESET, FULL):
        assert not checks & set(ids(src, cfg))


def test_however_and_whereas_are_avoided_only_through_preset_values():
    """M15: the however/whereas ban lives in connective.avoid of a preset, not in a common or field term."""
    for v in FULL.vocabulary:
        if v["origin"]["kind"] != "preset":
            assert not re.search(r"\bhowever\b|\bwhereas\b", v["term"], re.I), v["_at"]
    assert COMMON.dimensions["connective.avoid"]["value"] == "none"
    assert "however" in PRESET.dimensions["connective.avoid"]["value"]

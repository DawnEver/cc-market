"""Tests for academia.referee.workbook_columns: column naming, grouping and cell values."""

from __future__ import annotations

import pytest

from academia.referee import workbook_columns as wc


def test_readable_shows_rates_as_percentages():
    assert wc.readable("coi_rate_recent", "0.25") == "25%"
    assert wc.readable("coi_rate_recent", "n/a") == "n/a"
    assert wc.readable("h_index", "12") == "12"


@pytest.mark.parametrize(
    "minimum,maximum,expected",
    [
        ("3", "10", "between 3 and 10 years"),
        ("", "10", "under 10 years"),
        ("3", "", "at least 3 years"),
        ("", "", "any number of years"),
        ("x", "", "a stated number of years"),
    ],
)
def test_seniority_band_names_the_bounds_in_force(minimum, maximum, expected):
    assert wc.seniority_band(minimum, maximum) == expected


@pytest.mark.parametrize(
    "value,expected",
    [("", None), ("True", True), ("False", False), ("3", 3), ("2.5", 2.5), ("abc", "abc")],
)
def test_cast_reads_csv_text_as_typed_values(value, expected):
    assert wc.cast(value) == expected


def test_dimension_of_groups_identity_decision_and_reasoning():
    assert wc.dimension_of(wc.IDENTITY_COLUMNS[0]) == "Identity"
    assert wc.dimension_of("recommend_for_reviewer") == "Decision"
    assert wc.dimension_of("reasoning") == "Reasoning"
    assert wc.dimension_of("locator_wos_url") == "Reviewer Locator (imported)"
    assert wc.dimension_of("no_rule_makes_this") == ""


def test_dimension_of_prefers_the_longest_rule_prefix():
    rule, label = max(wc.RULE_DIMENSIONS.items(), key=lambda item: len(item[0]))
    assert wc.dimension_of(f"{rule}_verdict") == label


def test_missing_thresholds_only_checks_present_columns():
    assert wc.missing_thresholds([]) == []

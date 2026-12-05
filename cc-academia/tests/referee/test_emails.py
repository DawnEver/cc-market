"""What counts as a personal address and whose it is."""

from __future__ import annotations

from academia.core.models import Person
from academia.referee import emails as email_module


def test_role_addresses_are_not_treated_as_personal():
    found = email_module.extract_emails(
        "Contact info@uni.edu.example or grace.expert@uni.edu.example"
    )
    assert "info@uni.edu.example" not in found
    assert "grace.expert@uni.edu.example" in found


def test_an_address_must_match_the_person_to_be_used():
    person = Person(person_id="p", display_name="Grace Expert")
    emails = ["someone.else@uni.edu.example", "g.expert@uni.edu.example"]
    assert email_module.match_email_to_person(emails, person) == "g.expert@uni.edu.example"


def test_an_unrelated_departmental_address_is_rejected():
    """Otherwise the invitation reaches whoever appeared first on the page."""
    person = Person(person_id="p", display_name="Grace Expert")
    assert email_module.match_email_to_person(["postgrad.office@uni.edu.example"], person) == ""

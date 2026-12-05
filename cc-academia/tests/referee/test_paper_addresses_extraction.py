"""Reading addresses out of page text and attributing them to the right person."""

from __future__ import annotations

import pytest

from academia.core.models import Person
from academia.referee import paper_addresses
from conftest import extra

from .pdf_fixtures import one_page_pdf, three_page_pdf


@pytest.mark.parametrize(
    "address",
    [
        "permissions@elsevier.com",
        "onlinelibrary@wiley.com",
        "support@mdpi.com",
        "reprints@ieee.org",
    ],
)
def test_known_publisher_domains_are_rejected(address):
    assert paper_addresses.is_publisher_address(address)


def test_a_university_address_is_not_rejected():
    assert not paper_addresses.is_publisher_address("g.liu@ujs.edu.cn.example")


def test_grouped_pdf_addresses_are_expanded_before_matching():
    from academia.referee.emails import extract_emails

    text = "Email: {justin.j.scheidler, thomas.tallerico, aaron.d.anderson-1}@nasa.gov.example"

    assert extract_emails(text) == [
        "justin.j.scheidler@nasa.gov.example",
        "thomas.tallerico@nasa.gov.example",
        "aaron.d.anderson-1@nasa.gov.example",
    ]


def test_common_public_address_obfuscation_is_normalized():
    from academia.referee.emails import extract_emails

    assert extract_emails("gabriel.weissitsch(at)jku.at.example") == [
        "gabriel.weissitsch@jku.at.example"
    ]


def test_pdf_spacing_and_fullwidth_at_are_normalized():
    from academia.referee.emails import extract_emails

    assert extract_emails("alice.smith @ example . edu") == ["alice.smith@example.edu"]
    assert extract_emails("alice.smith\uff20example.edu") == ["alice.smith@example.edu"]


def test_html_entities_and_cloudflare_email_are_decoded():
    from academia.referee.emails import extract_emails

    assert extract_emails("alice&#64;example&#46;edu") == ["alice@example.edu"]
    encoded = "6b0a0702080e2b0e130a061b070e450e0f1e"
    assert extract_emails(f'<a data-cfemail="{encoded}">protected</a>') == ["alice@example.edu"]


def test_email_split_across_html_elements_is_joined():
    from academia.referee.emails import extract_emails

    assert extract_emails("<span>alice.smith</span><i>@</i><span>example.edu</span>") == [
        "alice.smith@example.edu"
    ]


def test_email_fragments_do_not_join_the_next_block_heading():
    from academia.referee.emails import extract_emails

    page = "<div><span>jad23</span><span>@example.edu</span></div><h2>Masters</h2>"
    assert extract_emails(page) == ["jad23@example.edu"]


def test_visible_email_fragments_are_normalized_after_markup_removal():
    from academia.referee.emails import extract_emails

    page = "<div>jad23</div><div>[at]</div><div>example.edu</div><h2>Masters</h2>"
    assert extract_emails(page) == ["jad23@example.edu"]


def test_sentence_punctuation_does_not_turn_a_heading_into_a_domain():
    from academia.referee.emails import extract_emails

    page = "<p>jad23@example.edu.</p><h2>Masters</h2>"
    assert extract_emails(page) == ["jad23@example.edu"]


def test_numbered_initials_are_weak_and_ambiguous_matches_stay_blank():
    from academia.referee.emails import match_email_to_person, match_strength

    person = Person(person_id="p", display_name="Jane Ann Doe")
    assert match_strength("jad23@example.edu", person) == 1
    assert match_strength("jadx23@example.edu", person) == 0
    assert match_strength("ja23@example.edu", person) == 0
    assert match_email_to_person(["jad23@example.edu"], person) == "jad23@example.edu"
    assert match_email_to_person(["jad23@example.edu", "jad24@example.edu"], person) == ""
    short_given = Person(person_id="p2", display_name="Sa Ann Doe")
    assert match_strength("dsa23@example.edu", short_given) == 1


def test_percent_encoded_mailto_is_decoded():
    assert paper_addresses.extract_page_emails('<a href="mailto:alice.smith%40example.edu">') == [
        "alice.smith@example.edu"
    ]


# ------------------------------------------------ attributing to the right person


def test_initials_plus_surname_is_a_strong_match():
    from academia.referee.emails import match_strength

    person = Person(person_id="p", display_name="Anna Berg")
    assert match_strength("aberg@ujs.edu.cn.example", person) == 2
    assert match_strength("anna.berg@ujs.edu.cn.example", person) == 2


def test_two_letter_surname_and_punctuated_variants_are_normalized():
    from academia.referee.emails import match_strength

    yang_lu = Person(person_id="lu", display_name="Yang Lu", names=["Lu, Yang"])
    qiang_li = Person(person_id="li", display_name="Qiang Li", names=["Li Qiang"])

    assert match_strength("yanglu@bjtu.edu.cn.example", yang_lu) == 2
    assert match_strength("liqiang@njust.edu.cn.example", qiang_li) == 2


def test_a_bare_surname_is_only_a_weak_match():
    from academia.referee.emails import match_strength

    person = Person(person_id="p", display_name="Guohai Liu")
    assert match_strength("wei.liu@ujs.edu.cn.example", person) == 1
    assert match_strength("zhang@ujs.edu.cn.example", person) == 0


def test_a_directory_page_does_not_attribute_a_namesakes_address():
    """A department listing carries dozens of addresses and several surnames.

    Matching on the surname alone is how an invitation reaches the wrong Liu.
    """
    from academia.referee.emails import match_email_to_person

    person = Person(person_id="p", display_name="Guohai Liu")
    directory = [
        "wei.liu@ujs.edu.cn.example",
        "hui.liu@ujs.edu.cn.example",
        "zhang@ujs.edu.cn.example",
    ]

    assert match_email_to_person(directory, person) == ""


def test_the_right_person_is_still_found_on_a_directory_page():
    from academia.referee.emails import match_email_to_person

    person = Person(person_id="p", display_name="Anna Berg")
    directory = [
        "wei.berg@ujs.edu.cn.example",
        "aberg@ujs.edu.cn.example",
        "zhang@ujs.edu.cn.example",
    ]

    assert match_email_to_person(directory, person) == "aberg@ujs.edu.cn.example"


def test_a_sole_weak_match_on_a_personal_page_is_accepted():
    """On someone's own profile page there is no one else it could belong to."""
    from academia.referee.emails import match_email_to_person

    person = Person(person_id="p", display_name="Guohai Liu")
    assert match_email_to_person(["liu@ujs.edu.cn.example"], person) == "liu@ujs.edu.cn.example"


def test_a_sole_surname_match_is_not_attributed_on_a_coauthored_paper():
    from academia.referee.emails import match_email_to_person

    person = Person(person_id="p", display_name="Syed Sabir Hussain Bukhari")
    assert not match_email_to_person(["asif.hussain@example.edu"], person, allow_weak=False)


def test_a_page_on_the_institutions_own_domain_is_an_institutional_profile():
    """mcmaster.ca is a university even though the domain does not say so."""
    from academia.referee.email_discovery import email_source_for

    assert (
        email_source_for(
            "https://www.eng.mcmaster.ca.example/ece/faculty/x", "bilginb@mcmaster.ca.example"
        )
        == "institutional_profile"
    )
    assert (
        email_source_for("https://somelab.example.org/team", "person@gmail.com.example")
        == "lab_homepage"
    )


def test_an_all_initials_local_part_is_a_weak_match():
    """ "gww" is Geng Wei Wei, and "ys" is Yilmaz Sozer.

    An address that is nothing but the person's initials is the ordinary form on
    Chinese university staff pages and on plenty of US ones. Scoring it zero
    discarded a correct address that was sitting in plain sight on the page we
    had already fetched. It is only ever *weak*: on a directory listing, initials
    collide even more readily than surnames do, so the sole-match rule still
    decides whether it is used.
    """
    from academia.referee.emails import match_strength

    geng = Person(person_id="p", display_name="Weiwei Geng")
    assert match_strength("gww@njust.edu.cn.example", geng) == 1

    sozer = Person(person_id="p", display_name="Yilmaz Sozer")
    assert match_strength("ys@uakron.edu.example", sozer) == 1


def test_initials_belonging_to_someone_else_are_not_a_match():
    from academia.referee.emails import match_strength

    geng = Person(person_id="p", display_name="Weiwei Geng")
    assert match_strength("apsc-zzr@nuaa.edu.cn.example", geng) == 0
    assert match_strength("gg@example.edu", geng) == 0


def test_a_sole_initials_address_on_a_staff_page_is_accepted():
    from academia.referee.emails import match_email_to_person

    geng = Person(person_id="p", display_name="Weiwei Geng")
    page = ["apsc-zzr@nuaa.edu.cn.example", "gww@njust.edu.cn.example"]

    assert match_email_to_person(page, geng) == "gww@njust.edu.cn.example"


def test_a_package_version_is_not_an_address():
    """ "bootstrap@5.1.3" sits in the <script> tags of most modern staff pages.

    It has the shape of an address and none of the substance. A real top-level
    domain is alphabetic, which is enough to tell the two apart.
    """
    from academia.referee.emails import extract_emails

    page = "bootstrap@5.1.3 jquery-ui@6.0 ys@uakron.edu.example"

    assert extract_emails(page) == ["ys@uakron.edu.example"]


def test_author_proximity_uses_visible_html_not_markup():
    from academia.core.models import Person
    from academia.referee.emails import match_email_in_text

    person = Person(person_id="person-sabir", display_name="Syed Sabir Hussain Bukhari")
    markup = "x" * 500
    page = (
        "<section><h2>Syed Sabir Hussain Bukhari</h2>"
        f'<div data-layout="{markup}" class="contact">'
        "<span>Email</span>: sabir@iba-suk.edu.pk.example</div></section>"
    )

    assert match_email_in_text(page, person) == "sabir@iba-suk.edu.pk.example"


def test_proximity_does_not_choose_between_multiple_nearby_addresses(conn):
    from academia.referee.emails import match_email_in_text

    person = Person(person_id="p", display_name="Ada Expert")
    text = "Ada Expert; lab@uni.edu.example; assistant@uni.edu.example"

    assert match_email_in_text(text, person) == ""


def test_pdf_text_falls_back_when_the_layout_reader_is_absent(monkeypatch):
    """CI excludes the git-only reader, and so does any offline install.

    Going dark there would mean an address printed only in a PDF footnote — the
    one the editorial system does not already have — silently stops being
    found, with a debug line as the only trace.
    """
    pytest.importorskip(**extra("pdf", module="fitz"))
    import builtins

    real_import = builtins.__import__

    def without_ingest(name, *args, **kwargs):
        if name == "paper_pdf_ingest":
            raise ImportError("no git dependency here")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_ingest)

    assert "fallback@uni.edu.example" in paper_addresses.pdf_text(
        one_page_pdf("write to fallback@uni.edu.example")
    )


def test_pdf_front_pages_bounds_the_pages_read_but_keeps_the_last_page():
    """A long PDF is cut to its first pages plus the biography page."""
    body = three_page_pdf(
        "front matter front@uni.edu.example",
        "manuscript body body@uni.edu.example",
        "author biography back@uni.edu.example",
    )

    text = paper_addresses.pdf_text(body, front_pages=1)

    assert "front@uni.edu.example" in text
    assert "body@uni.edu.example" not in text
    assert "back@uni.edu.example" in text
    assert "body@uni.edu.example" in paper_addresses.pdf_text(body, front_pages=0)

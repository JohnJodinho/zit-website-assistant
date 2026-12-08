from __future__ import annotations

from app.chat.answer import answer_is_grounded, strip_unapproved_links
from app.contacts import ContactAction
from app.content.snapshot import SnapshotLink
from app.search.hybrid import SearchHit


def test_answer_validator_allows_only_retrieved_phone_and_approved_urls() -> None:
    hit = SearchHit("phone", "contact", 1.0, "Call 08012345678.", 1.0, 1.0)
    link = SnapshotLink(
        link_key="contact",
        kind="contact",
        label="Admissions",
        url="https://zit.edu.gh/admissions",
        description="Contact Admissions",
        aliases=(),
        priority=1,
    )

    assert answer_is_grounded(
        "Call 08012345678. Visit https://zit.edu.gh/admissions.",
        [hit],
        [link],
    )
    assert not answer_is_grounded("Call 08099999999.", [hit], [link])
    assert not answer_is_grounded("Visit https://example.com.", [hit], [link])


def test_unapproved_markdown_and_bare_urls_are_removed_without_losing_link_labels() -> None:
    approved = SnapshotLink(
        link_key="admissions",
        kind="contact",
        label="Admissions",
        url="https://zit.edu.gh/admissions",
        description="",
        aliases=(),
        priority=1,
    )

    answer = strip_unapproved_links(
        "Use [our site](https://evil.example/apply) or https://evil.example/form. "
        "Approved: https://zit.edu.gh/admissions.",
        [approved],
    )

    assert answer == "Use our site. Approved: https://zit.edu.gh/admissions."
    assert answer_is_grounded(answer, [], [approved])


def test_official_contact_actions_are_allowed_but_invented_targets_are_stripped() -> None:
    contacts = (
        ContactAction("email", "Email ZIT", "mailto:info@zibeh.ng"),
        ContactAction("phone", "Call ZIT", "tel:+2348147829544"),
        ContactAction("whatsapp", "WhatsApp Mr. Ernest", "https://wa.me/2349069320482"),
    )

    answer = strip_unapproved_links(
        "Use [Email ZIT](mailto:info@zibeh.ng) or [fake](mailto:other@example.com).",
        [],
        contacts,
    )

    assert answer == "Use [Email ZIT](mailto:info@zibeh.ng) or fake."
    assert answer_is_grounded(answer, [], [], contacts)
    assert not answer_is_grounded("Call +2348000000000.", [], [], contacts)

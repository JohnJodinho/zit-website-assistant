from __future__ import annotations

from uuid import UUID

from app.chat.retrieval import ChatPlan
from app.chat.streaming import _meta
from app.contacts import load_contact_actions


def test_official_contact_actions_use_the_approved_link_formats() -> None:
    actions = load_contact_actions()

    assert [(action.kind, action.label, action.url) for action in actions] == [
        ("email", "Email ZIT", "mailto:info@zibeh.ng"),
        ("phone", "Call ZIT", "tel:+2348147829544"),
        ("whatsapp", "WhatsApp Mr. Ernest", "https://wa.me/2349069320482"),
    ]


def test_contact_actions_are_serialized_in_chat_metadata() -> None:
    actions = load_contact_actions()
    plan = ChatPlan(
        path="not_sure",
        intent=(),
        answer="Please contact ZIT.",
        prompt=None,
        links=(),
        hits=(),
        degraded=True,
        confidence={},
        contact_actions=actions,
    )

    meta = _meta(plan, UUID(int=1), None)

    assert meta["contact"] == [
        {"kind": "email", "label": "Email ZIT", "url": "mailto:info@zibeh.ng"},
        {"kind": "phone", "label": "Call ZIT", "url": "tel:+2348147829544"},
        {
            "kind": "whatsapp",
            "label": "WhatsApp Mr. Ernest",
            "url": "https://wa.me/2349069320482",
        },
    ]

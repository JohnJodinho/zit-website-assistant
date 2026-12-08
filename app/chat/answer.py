from __future__ import annotations

import re
from collections.abc import Sequence

from app.contacts import ContactAction
from app.content.snapshot import SnapshotLink
from app.search.hybrid import SearchHit

_LINK_TARGET = re.compile(r"(?:https?://|mailto:|tel:)[^\s)>\]]+", re.I)
_MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)", re.I)
_PHONE = re.compile(r"(?<!\w)(?:\+?234|0)(?:[\s().-]*\d){10,13}(?!\w)")


def answer_is_grounded(
    answer: str,
    hits: Sequence[SearchHit],
    links: Sequence[SnapshotLink],
    contact_actions: Sequence[ContactAction] = (),
) -> bool:
    context = "\n".join(hit.text for hit in hits)
    allowed_targets = _allowed_targets(links, contact_actions)
    if any(target.rstrip(".,;:") not in allowed_targets for target in _LINK_TARGET.findall(answer)):
        return False
    allowed_phones = {_digits(value) for value in _PHONE.findall(context)}
    allowed_phones.update(_contact_phone_digits(contact_actions))
    return all(_digits(value) in allowed_phones for value in _PHONE.findall(answer))


def strip_unapproved_links(
    answer: str,
    links: Sequence[SnapshotLink],
    contact_actions: Sequence[ContactAction] = (),
) -> str:
    allowed_targets = _allowed_targets(links, contact_actions)

    def replace_markdown_link(match: re.Match[str]) -> str:
        url = match.group(2).rstrip(".,;:")
        return match.group(0) if url in allowed_targets else match.group(1)

    def replace_unapproved_target(match: re.Match[str]) -> str:
        target = match.group(0)
        normalized_target = target.rstrip(".,;:")
        return target if normalized_target in allowed_targets else target[len(normalized_target) :]

    sanitized = _MARKDOWN_LINK.sub(replace_markdown_link, answer)
    sanitized = _LINK_TARGET.sub(replace_unapproved_target, sanitized)
    sanitized = re.sub(r"\b(?:and|or)\s+([,.;!?])", r"\1", sanitized)
    sanitized = re.sub(r":\s*([.!?])", r"\1", sanitized)
    return re.sub(r"\s+([,.;!?])", r"\1", sanitized)


def _allowed_targets(
    links: Sequence[SnapshotLink],
    contact_actions: Sequence[ContactAction],
) -> set[str]:
    return {
        target.rstrip(".,;:")
        for target in (
            *(link.url for link in links),
            *(action.url for action in contact_actions),
        )
    }


def _contact_phone_digits(contact_actions: Sequence[ContactAction]) -> set[str]:
    return {
        _digits(action.url) for action in contact_actions if action.kind in {"phone", "whatsapp"}
    }


def _digits(value: str) -> str:
    return "".join(character for character in value if character.isdigit())

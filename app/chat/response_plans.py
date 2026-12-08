from __future__ import annotations

import re

from app.chat.plan import ChatPlan, direct_chat_plan
from app.contacts import ContactAction
from app.content.snapshot import ContentSnapshot, SnapshotChunk, SnapshotLink
from app.search.hybrid import SearchHit

_TOKEN = re.compile(r"[a-z0-9]+")


def build_fast_response(
    question: str,
    intents: frozenset[str],
    entity: tuple[str, str] | None,
    snapshot: ContentSnapshot,
    contact_actions: tuple[ContactAction, ...],
) -> ChatPlan | None:
    if "contact" in intents:
        return _contact_plan(intents, snapshot, contact_actions)
    if "apply" in intents and entity is not None:
        apply_response = _apply_response(intents, entity, snapshot)
        if apply_response is not None:
            return apply_response
    if entity is None:
        return None
    field = _field_for_intent(intents)
    if field is None:
        return None
    return _field_response(intents, entity, field, snapshot, contact_actions)


def _apply_response(
    intents: frozenset[str],
    entity: tuple[str, str],
    snapshot: ContentSnapshot,
) -> ChatPlan | None:
    link = _entity_link(snapshot, entity[0], "apply")
    if link is None:
        return None
    return ChatPlan(
        path="apply",
        intent=tuple(sorted(intents)),
        answer=f"You can apply for {entity[1]} here: [{link.label}]({link.url})",
        prompt=None,
        links=(link,),
        hits=(),
        degraded=False,
        confidence={},
    )


def _field_response(
    intents: frozenset[str],
    entity: tuple[str, str],
    field: str,
    snapshot: ContentSnapshot,
    contact_actions: tuple[ContactAction, ...],
) -> ChatPlan | None:
    chunk = _entity_chunk(snapshot, entity[0], field)
    if chunk is None:
        return None
    value = chunk.metadata.get(field)
    if not isinstance(value, str) or not value.strip():
        return None
    answer = f"{entity[1]} — {field.replace('_', ' ')}: {value.strip()}."
    if field == "tuition":
        answer += " This is as of the release date; please confirm with Admissions."
    link_hit = SearchHit(
        chunk_key=chunk.chunk_key,
        doc_key=chunk.doc_key,
        score=1.0,
        text=chunk.text,
        vector_score=1.0,
        bm25_score=0.0,
    )
    return ChatPlan(
        path="field_lookup",
        intent=tuple(sorted(intents)),
        answer=answer,
        prompt=None,
        links=links_for_hits(snapshot, (link_hit,)),
        hits=(),
        degraded=False,
        confidence={"entity": 1.0},
        contact_actions=contact_actions if field == "tuition" else (),
    )


def match_entity(question: str, snapshot: ContentSnapshot) -> tuple[str, str] | None:
    normalized_question = " ".join(_TOKEN.findall(question.casefold()))
    matches: list[tuple[int, str, str]] = []
    seen: set[str] = set()
    for chunk in snapshot.chunks:
        details = _course_entity_details(chunk)
        if details is None:
            continue
        key, display_name, names = details
        if key in seen:
            continue
        seen.add(key)
        for name in names:
            match = _matching_entity_name(name, normalized_question, key, display_name)
            if match is not None:
                matches.append(match)
    if not matches:
        return None
    longest = max(length for length, _, _ in matches)
    best = {(key, name) for length, key, name in matches if length == longest}
    return next(iter(best)) if len(best) == 1 else None


def _course_entity_details(chunk: SnapshotChunk) -> tuple[str, str, tuple[str, ...]] | None:
    entity = chunk.metadata.get("entity")
    if not isinstance(entity, dict) or entity.get("type") != "course":
        return None
    key = entity.get("key")
    names = entity.get("names")
    if not isinstance(key, str) or not isinstance(names, list):
        return None
    title = chunk.metadata.get("title")
    display_name = title if isinstance(title, str) else key.removeprefix("course:")
    return key, display_name, tuple(name for name in names if isinstance(name, str))


def _matching_entity_name(
    name: str,
    normalized_question: str,
    key: str,
    display_name: str,
) -> tuple[int, str, str] | None:
    normalized_name = " ".join(_TOKEN.findall(name.casefold()))
    if len(normalized_name) < 4 or normalized_name not in normalized_question:
        return None
    return len(normalized_name), key, display_name


def match_category(
    question: str,
    snapshot: ContentSnapshot,
) -> tuple[str, tuple[str, ...]] | None:
    normalized_question = " ".join(_TOKEN.findall(question.casefold()))
    categories: dict[str, set[str]] = {}
    labels: dict[str, str] = {}
    for chunk in snapshot.chunks:
        category = chunk.metadata.get("category")
        title = chunk.metadata.get("title")
        if (
            chunk.kind != "course_facts"
            or not isinstance(category, str)
            or not isinstance(title, str)
        ):
            continue
        normalized_category = " ".join(_TOKEN.findall(category.casefold()))
        if normalized_category and normalized_category in normalized_question:
            categories.setdefault(normalized_category, set()).add(title)
            labels[normalized_category] = category
    if not categories:
        return None
    longest = max(len(category) for category in categories)
    matches = [category for category in categories if len(category) == longest]
    if len(matches) != 1:
        return None
    matched = matches[0]
    return labels[matched], tuple(sorted(categories[matched]))


def category_response(
    category: str,
    courses: tuple[str, ...],
    intents: frozenset[str],
) -> ChatPlan:
    course_list = ", ".join(courses)
    answer = (
        f"Courses in {category} include: {course_list}. "
        "Which specific course would you like to apply for?"
    )
    return direct_chat_plan("category_apply", answer, intents)


def links_for_hits(
    snapshot: ContentSnapshot,
    hits: tuple[SearchHit, ...],
) -> tuple[SnapshotLink, ...]:
    keys: set[str] = set()
    for hit in hits:
        chunk = next((item for item in snapshot.chunks if item.chunk_key == hit.chunk_key), None)
        if chunk is None:
            continue
        values = chunk.metadata.get("link_keys")
        if isinstance(values, list):
            keys.update(value for value in values if isinstance(value, str))
    return tuple(link for link in snapshot.links if link.link_key in keys)


def mentions_contact(answer: str) -> bool:
    lowered = answer.casefold()
    return any(
        phrase in lowered
        for phrase in ("contact", "admissions", "whatsapp", "call zit", "email zit")
    )


def _field_for_intent(intents: frozenset[str]) -> str | None:
    for intent, field in (
        ("fee", "tuition"),
        ("duration", "duration"),
        ("requirements", "entry_requirements"),
    ):
        if intent in intents:
            return field
    return None


def _entity_chunk(
    snapshot: ContentSnapshot,
    entity_key: str,
    field: str,
) -> SnapshotChunk | None:
    for chunk in snapshot.chunks:
        entity = chunk.metadata.get("entity")
        if (
            chunk.kind == "course_facts"
            and isinstance(entity, dict)
            and entity.get("key") == entity_key
            and isinstance(chunk.metadata.get(field), str)
        ):
            return chunk
    return None


def _entity_link(
    snapshot: ContentSnapshot,
    entity_key: str,
    action: str,
) -> SnapshotLink | None:
    suffix = entity_key.removeprefix("course:")
    link_key = f"{action}:{suffix}"
    return next((link for link in snapshot.links if link.link_key == link_key), None)


def _contact_plan(
    intents: frozenset[str],
    snapshot: ContentSnapshot,
    contact_actions: tuple[ContactAction, ...],
) -> ChatPlan:
    link = next((item for item in snapshot.links if item.link_key == "contact:admissions"), None)
    if link is None:
        return direct_chat_plan(
            "contact",
            "Please contact ZIT Admissions for assistance.",
            intents,
            contact_actions=contact_actions,
        )
    return ChatPlan(
        path="contact",
        intent=tuple(sorted(intents)),
        answer=f"Please contact ZIT Admissions here: [{link.label}]({link.url})",
        prompt=None,
        links=(link,),
        hits=(),
        degraded=False,
        confidence={},
        contact_actions=contact_actions,
    )

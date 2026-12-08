from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, TypeAdapter

ContactActionKind = Literal["email", "phone", "whatsapp"]


@dataclass(frozen=True, slots=True)
class ContactAction:
    kind: ContactActionKind
    label: str
    url: str


class _ContactRecord(BaseModel):
    person: str
    name: str
    email: str | None = None
    phone: str | None = None
    is_whatsapp: bool = False


_CONTACTS_PATH = Path(__file__).resolve().parents[1] / "docs" / "contacts" / "contacts.json"


def load_contact_actions(path: Path = _CONTACTS_PATH) -> tuple[ContactAction, ...]:
    records = TypeAdapter(list[_ContactRecord]).validate_python(
        json.loads(path.read_text(encoding="utf-8"))
    )
    zit_contact = next((record for record in records if record.person.casefold() == "zit"), None)
    whatsapp_contact = next((record for record in records if record.is_whatsapp), None)
    if zit_contact is None or whatsapp_contact is None:
        raise ValueError("The contact file must contain ZIT and WhatsApp contacts.")
    if not zit_contact.email or not _is_email(zit_contact.email):
        raise ValueError("The ZIT contact must have a valid email address.")
    if not zit_contact.phone or not _is_e164_phone(zit_contact.phone):
        raise ValueError("The ZIT contact must have a valid phone number.")
    if not whatsapp_contact.phone or not _is_e164_phone(whatsapp_contact.phone):
        raise ValueError("The WhatsApp contact must have a valid phone number.")

    whatsapp_number = "".join(
        character for character in whatsapp_contact.phone if character.isdigit()
    )
    return (
        ContactAction("email", "Email ZIT", f"mailto:{zit_contact.email}"),
        ContactAction("phone", "Call ZIT", f"tel:{zit_contact.phone}"),
        ContactAction("whatsapp", "WhatsApp Mr. Ernest", f"https://wa.me/{whatsapp_number}"),
    )


def _is_email(value: str) -> bool:
    local, separator, domain = value.partition("@")
    return bool(separator and local and "." in domain and not any(char.isspace() for char in value))


def _is_e164_phone(value: str) -> bool:
    return value.startswith("+") and value[1:].isdigit() and 8 <= len(value) <= 16

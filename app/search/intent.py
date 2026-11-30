from __future__ import annotations

import random
import re
from dataclasses import dataclass
from typing import Literal

SmallTalkKind = Literal["greeting", "thanks", "goodbye"]


@dataclass(frozen=True, slots=True)
class IntentDefinition:
    label: str
    description: str
    examples: tuple[str, str, str]
    fast_path: bool = False


INTENT_DEFINITIONS = (
    IntentDefinition(
        "contact",
        "Requests for official ZIT contact details or a person to speak with.",
        (
            "How can I contact admissions?",
            "Please give me the school WhatsApp number.",
            "I need the admissions email address.",
        ),
        fast_path=True,
    ),
    IntentDefinition(
        "apply",
        "Requests about applying, enrolling, or registering for a named course.",
        (
            "How do I apply for cybersecurity?",
            "Where can I enrol for data analytics?",
            "I want to register for the multimedia course.",
        ),
        fast_path=True,
    ),
    IntentDefinition(
        "fee",
        "Requests for the tuition, fee, price, or cost of a named course.",
        (
            "How much is cybersecurity?",
            "What is the tuition fee for data analytics?",
            "Abeg, how much does multimedia cost?",
        ),
        fast_path=True,
    ),
    IntentDefinition(
        "duration",
        "Requests about how long a named course or programme takes.",
        (
            "How long is the cybersecurity course?",
            "What is the duration of data analytics?",
            "How many months does multimedia take?",
        ),
        fast_path=True,
    ),
    IntentDefinition(
        "requirements",
        "Requests for admission qualifications or entry requirements for a named course.",
        (
            "What are the entry requirements for cybersecurity?",
            "Which qualifications do I need for data analytics?",
            "Can I study multimedia with my results?",
        ),
        fast_path=True,
    ),
    IntentDefinition(
        "scholarship",
        "Requests about scholarships, sponsorship, grants, or financial aid.",
        (
            "Does ZIT offer scholarships?",
            "Can I get financial aid for my course?",
            "Are there tuition grants available?",
        ),
    ),
    IntentDefinition(
        "list_courses",
        "Requests to list or browse the courses and programmes offered by ZIT.",
        (
            "Which courses does ZIT offer?",
            "Show me the available programmes.",
            "What can I study at the institute?",
        ),
    ),
    IntentDefinition(
        "compare",
        "Requests to compare two or more courses or programmes.",
        (
            "Compare cybersecurity and data analytics.",
            "Which is different between multimedia and networking?",
            "Help me choose between these two courses.",
        ),
    ),
    IntentDefinition(
        "other_deadline",
        "Requests about registration dates, application deadlines, or the next cohort.",
        (
            "When does registration close?",
            "What is the deadline for the next cohort?",
            "When will the next intake begin?",
        ),
    ),
    IntentDefinition(
        "other_schedule",
        "Requests about class schedules, timetables, or study hours.",
        (
            "What time are classes held?",
            "Can I see the course timetable?",
            "Are lessons on weekends?",
        ),
    ),
    IntentDefinition(
        "other_results",
        "Requests about results, grades, examinations, or certificates.",
        (
            "When will examination results be released?",
            "How do I collect my certificate?",
            "Where can I check my grades?",
        ),
    ),
    IntentDefinition(
        "other_facts",
        "General factual questions about ZIT that do not request a fast-path action.",
        ("Where is ZIT located?", "Who founded the institute?", "How many campuses does ZIT have?"),
    ),
    IntentDefinition(
        "other_facilities",
        "Requests about facilities, equipment, accommodation, or campus services.",
        (
            "Does the school have a library?",
            "Is accommodation available for students?",
            "What facilities are on campus?",
        ),
    ),
    IntentDefinition(
        "other_general",
        "Unrelated, out-of-scope, or unclear questions that do not ask about ZIT services.",
        (
            "What is the weather today?",
            "Write me a poem about the moon.",
            "Can you solve this unrelated maths problem?",
        ),
    ),
    IntentDefinition(
        "other_multiple",
        "Messages combining multiple different requests or asking an unclear, mixed question.",
        (
            "Tell me the fee and duration and compare two courses.",
            "I need the deadline and the contact number.",
            "What courses are offered and when do classes start?",
        ),
    ),
)

FAST_PATH_LABELS = frozenset(
    definition.label for definition in INTENT_DEFINITIONS if definition.fast_path
)

INTENT_DOCUMENTS = tuple(
    (definition.label, text)
    for definition in INTENT_DEFINITIONS
    for text in (
        f"Intent: {definition.label}. {definition.description}",
        *(
            f"Intent: {definition.label}. {definition.description} Example question: {example}"
            for example in definition.examples
        ),
    )
)

SMALLTALK_REPLIES: dict[SmallTalkKind, tuple[str, ...]] = {
    "greeting": (
        "Hello! I can help with ZIT courses, fees, duration, and applications.",
        "Hi there! What would you like to know about ZIT?",
        "Good to hear from you. How can I help with ZIT today?",
        "Welcome! Ask me about ZIT courses or admissions.",
        "Hello! What information about ZIT can I help you find?",
    ),
    "thanks": (
        "You're welcome! Let me know if you have another question about ZIT.",
        "Happy to help.",
        "You're very welcome. What else would you like to know?",
        "Glad I could help with your ZIT question.",
        "No problem! I'm here if you need more information.",
    ),
    "goodbye": (
        "Goodbye! Feel free to come back with another question about ZIT.",
        "Take care, and have a good day.",
        "See you next time!",
        "Bye for now. I hope the information was helpful.",
        "Goodbye, and all the best with your plans.",
    ),
}

_SMALLTALK_PHRASES: dict[SmallTalkKind, tuple[str, ...]] = {
    "greeting": (
        "hi",
        "hello",
        "hey",
        "hey there",
        "good morning",
        "good afternoon",
        "good evening",
        "howdy",
        "greetings",
    ),
    "thanks": (
        "thanks",
        "thanks a lot",
        "thank you",
        "many thanks",
        "much appreciated",
        "appreciate it",
        "cheers",
    ),
    "goodbye": (
        "bye",
        "goodbye",
        "see you",
        "see you later",
        "take care",
        "farewell",
        "good night",
    ),
}

_PUNCTUATION = re.compile(r"[^a-z0-9\s]+")


def _stretched_phrase_pattern(phrase: str) -> re.Pattern[str]:
    words = phrase.split()
    expression = r"\s+".join(
        "".join(f"{re.escape(character)}+" for character in word) for word in words
    )
    return re.compile(expression)


_SMALLTALK_PATTERNS = {
    kind: tuple(_stretched_phrase_pattern(phrase) for phrase in phrases)
    for kind, phrases in _SMALLTALK_PHRASES.items()
}


def match_smalltalk(message: str) -> SmallTalkKind | None:
    normalized = " ".join(_PUNCTUATION.sub("", message.casefold()).split())
    for kind, patterns in _SMALLTALK_PATTERNS.items():
        if any(pattern.fullmatch(normalized) for pattern in patterns):
            return kind
    return None


def choose_smalltalk_reply(kind: SmallTalkKind) -> str:
    return random.choice(SMALLTALK_REPLIES[kind])

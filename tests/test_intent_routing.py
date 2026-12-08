from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
from app.config import Settings
from app.search.cohere_client import CohereIntentClient, CohereIntentError
from app.search.cohere_usage import _RESERVE_CALL, reserve_cohere_call
from app.search.intent import (
    FAST_PATH_LABELS,
    INTENT_DOCUMENTS,
    SMALLTALK_REPLIES,
    choose_smalltalk_reply,
    match_smalltalk,
)
from app.search.intent_router import IntentRoute, choose_route, classify_message
from pydantic import SecretStr
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

SMALLTALK_CASES = (
    ("Hiiiiiiii", "greeting"),
    ("Hiii", "greeting"),
    ("hiiiiiiii!!!", "greeting"),
    ("HELLO", "greeting"),
    ("Helllooooo!!!", "greeting"),
    ("Heelllloooo 👋", "greeting"),
    ("Hey there!!!", "greeting"),
    ("Goooood Mooorning ☀️", "greeting"),
    ("GOOD AFTERNOON", "greeting"),
    ("good evening...", "greeting"),
    ("Howdy!!!", "greeting"),
    ("Greetings 👋", "greeting"),
    ("Hi?!", "greeting"),
    ("H-e-l-l-o", "greeting"),
    ("h e y", None),
    ("hello 😊", "greeting"),
    ("HELLO!!! 👋🙂", "greeting"),
    ("Good morning!!!", "greeting"),
    ("Good afternoon 👋", "greeting"),
    ("Good evening!!!", "greeting"),
    ("Heyyyyy there", "greeting"),
    ("Thanks!!", "thanks"),
    ("THANKS A LOT!!", "thanks"),
    ("Thank you!!! 😊", "thanks"),
    ("Thankkkk youuuu", "thanks"),
    ("Many thanks...", "thanks"),
    ("Much appreciated!", "thanks"),
    ("Appreciate it 🙏", "thanks"),
    ("Cheers!!!", "thanks"),
    ("thaaanks", "thanks"),
    ("Thank you very much", None),
    ("thanks for the help!!!", None),
    ("Thanks, what are the fees?", None),
    ("Thank you for the tuition details", None),
    ("THANKS 😊", "thanks"),
    ("Many thanks 👋", "thanks"),
    ("Much appreciated!!!", "thanks"),
    ("Appreciate it!!!", "thanks"),
    ("cheeeers", "thanks"),
    ("Thanks a lot 🙏", "thanks"),
    ("Thank you so much", None),
    ("byyyyeee", "goodbye"),
    ("BYE!!! 👋", "goodbye"),
    ("Goodbye...", "goodbye"),
    ("See you!!!", "goodbye"),
    ("See you later 😊", "goodbye"),
    ("Take care!!", "goodbye"),
    ("Farewell 👋", "goodbye"),
    ("Good night!!!", "goodbye"),
    ("b-y-e", "goodbye"),
    ("byeeeeee", "goodbye"),
    ("Good night, what courses do you offer?", None),
    ("Bye, please tell me the fee", None),
    ("Hello, how can I apply for Physics?", None),
    ("Hi, what courses do you offer?", None),
    ("Good morning, how much is cybersecurity?", None),
    ("See you later, when does enrollment close?", None),
    ("not hello", None),
    ("hello there, how are you?", None),
    ("", None),
    ("👋🙂", None),
)


@pytest.mark.parametrize(("message", "expected"), SMALLTALK_CASES)
def test_smalltalk_gate_matches_only_complete_phrases(
    message: str,
    expected: str | None,
) -> None:
    assert match_smalltalk(message) == expected


def test_smalltalk_reply_is_chosen_from_its_own_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.search.intent.random.choice", lambda choices: choices[-1])

    assert choose_smalltalk_reply("thanks") == SMALLTALK_REPLIES["thanks"][-1]


def test_intent_documents_are_labeled_and_below_cohere_limit() -> None:
    assert len(INTENT_DOCUMENTS) <= 100
    assert {label for label, _ in INTENT_DOCUMENTS} >= FAST_PATH_LABELS
    assert all(text.startswith(f"Intent: {label}.") for label, text in INTENT_DOCUMENTS)


def test_cautious_router_accepts_one_clear_fast_intent() -> None:
    route = choose_route(
        {"fee": 0.8, "duration": 0.1, "other_deadline": 0.05},
        {"fee": 0.5, "duration": 0.5},
        0.1,
    )

    assert route.fast_path is True
    assert route.top_label == "fee"
    assert route.reason == "confident_fast_intent"


def test_cautious_router_sends_multiple_or_uncertain_intents_to_search() -> None:
    multiple = choose_route(
        {"fee": 0.8, "duration": 0.75, "other_deadline": 0.05},
        {"fee": 0.5, "duration": 0.5},
        0.02,
    )
    uncertain = choose_route(
        {"fee": 0.4, "duration": 0.1, "other_deadline": 0.05},
        {"fee": 0.5, "duration": 0.5},
        0.02,
    )

    assert multiple.fast_path is False
    assert multiple.reason == "multiple_fast_intents"
    assert uncertain.fast_path is False
    assert uncertain.reason == "below_intent_threshold"


def test_other_label_never_takes_a_fast_path() -> None:
    route = choose_route(
        {"other_deadline": 0.8, "apply": 0.2},
        {"apply": 0.1},
        0.01,
    )

    assert route.fast_path is False
    assert route.reason == "top_label_is_search_only"


def test_candidate_methods_are_configurable_for_comparison() -> None:
    scores = {"fee": 0.8, "duration": 0.75, "other_deadline": 0.05}
    thresholds = {"fee": 0.5, "duration": 0.5}

    top_ranked = choose_route(scores, thresholds, 0.1, "top_ranked")
    threshold_only = choose_route(scores, thresholds, 0.1, "threshold_only")
    cautious = choose_route(scores, thresholds, 0.1, "threshold_margin_other")

    assert top_ranked.fast_path is True
    assert threshold_only.fast_path is True
    assert cautious.fast_path is False


async def test_missing_cohere_key_skips_the_provider() -> None:
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(settings=Settings(_env_file=None)))
    )

    route = await classify_message(request, "How much is cybersecurity?")

    assert route.status == "unavailable"
    assert route.reason == "api_key_missing"
    assert route.scores == {}


async def test_whole_message_smalltalk_skips_intent_classification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.chat.retrieval import prepare_chat_plan

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(settings=Settings(_env_file=None)))
    )

    async def unexpected_classifier(*_: object) -> IntentRoute:
        raise AssertionError("smalltalk must not call the Cohere router")

    monkeypatch.setattr("app.chat.retrieval.classify_message", unexpected_classifier)
    plan = await prepare_chat_plan(request, "Helllo!!! 👋", None)

    assert plan.path == "greeting"
    assert plan.intent == ("greeting",)
    assert plan.answer in SMALLTALK_REPLIES["greeting"]


async def test_greeting_plus_question_is_sent_to_the_intent_classifier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.chat.retrieval import prepare_chat_plan

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(settings=Settings(_env_file=None)))
    )
    classified: list[str] = []

    async def classify(_: object, message: str) -> IntentRoute:
        classified.append(message)
        return IntentRoute(
            ("apply",), "apply", {"apply": 0.8}, False, "search", "scored", "test", 1
        )

    monkeypatch.setattr("app.chat.retrieval.classify_message", classify)
    plan = await prepare_chat_plan(request, "Hello, how can I apply for Physics?", None)

    assert classified == ["Hello, how can I apply for Physics?"]
    assert plan.path == "snapshot_unavailable"


async def test_cohere_provider_error_is_a_search_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.chat.retrieval import prepare_chat_plan
    from app.content.snapshot import ContentSnapshot, SnapshotChunk
    from app.search.cohere_client import CohereIntentError

    class _FailingClient:
        def __init__(self, *_: object) -> None:
            pass

        async def score(self, _: str) -> dict[str, float]:
            raise CohereIntentError("http_error:429")

    async def reserve(*args: object, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(allowed=True, calls_used=21, status="reserved")

    settings = Settings(
        _env_file=None,
        cohere_api_key=SecretStr("test-key"),
        gate_vector_min=0.1,
        gate_bm25_min=0.0,
    )
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(settings=settings, session_factory=object()))
    )
    monkeypatch.setattr("app.search.intent_router.CohereIntentClient", _FailingClient)
    monkeypatch.setattr("app.search.intent_router.reserve_cohere_call", reserve)
    vector = (1.0,) + (0.0,) * 767
    snapshot = ContentSnapshot(
        release_id=1,
        chunks=(
            SnapshotChunk(
                id="1",
                chunk_key="page:course",
                doc_key="page:course",
                kind="page",
                text="ZIT offers cybersecurity courses.",
                embed_text="ZIT cybersecurity course",
                token_count=5,
                metadata={},
                embedding=vector,
            ),
        ),
        links=(),
        loaded_at="test",
    )

    async def embed_query(_: object, __: str) -> tuple[float, ...]:
        return vector

    monkeypatch.setattr("app.chat.retrieval._query_vector", embed_query)

    plan = await prepare_chat_plan(
        request,
        "How much is cybersecurity?",
        snapshot,
    )

    assert plan.path == "retrieval"
    assert plan.intent == ()
    assert plan.prompt is not None


async def test_cohere_client_sends_v2_request_and_aggregates_examples() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v2/rerank"
        assert request.headers["Authorization"] == "Bearer test-key"
        payload = json.loads(request.content)
        assert payload["model"] == "rerank-v5.0-fast"
        assert len(payload["documents"]) == payload["top_n"] <= 100
        fee_indices = [index for index, (label, _) in enumerate(INTENT_DOCUMENTS) if label == "fee"]
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "index": index,
                        "relevance_score": 0.7 if index == fee_indices[-1] else 0.01,
                    }
                    for index in reversed(range(len(INTENT_DOCUMENTS)))
                ]
            },
        )

    transport = httpx.MockTransport(handle)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = CohereIntentClient(
            "test-key",
            "https://api.cohere.com",
            "rerank-v5.0-fast",
            2.0,
            http_client,
        )
        scores = await client.score("How much is cybersecurity?")

    assert scores["fee"] == 0.7
    assert len(scores) == len({label for label, _ in INTENT_DOCUMENTS})


@pytest.mark.parametrize(
    ("status_code", "body", "error"),
    [
        (429, {"message": "limited"}, "http_error:429"),
        (200, {"results": []}, "incomplete_results"),
        (200, {"results": [{"index": 999, "relevance_score": 0.1}]}, "invalid_score"),
    ],
)
async def test_cohere_client_rejects_bad_responses(
    status_code: int,
    body: dict[str, object],
    error: str,
) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(status_code, json=body))
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = CohereIntentClient(
            "test-key",
            "https://api.cohere.com",
            "rerank-v5.0-fast",
            2.0,
            http_client,
        )
        with pytest.raises(CohereIntentError, match=error):
            await client.score("hello")


async def test_cohere_client_fails_soft_for_timeout() -> None:
    def timeout(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("test timeout")

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout)) as http_client:
        client = CohereIntentClient(
            "test-key",
            "https://api.cohere.com",
            "rerank-v5.0-fast",
            2.0,
            http_client,
        )
        with pytest.raises(CohereIntentError, match="http_error:request"):
            await client.score("hello")


class _FakeResult:
    def __init__(self, row: tuple[int, int] | tuple[int] | None) -> None:
        self._row = row

    def first(self) -> tuple[int, ...] | None:
        return self._row


class _FakeSession:
    def __init__(
        self,
        rows: list[tuple[int, int] | tuple[int] | None],
        error: SQLAlchemyError | None = None,
    ) -> None:
        self.rows = rows
        self.error = error
        self.executed = []
        self.committed = False

    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def execute(self, statement: object, parameters: object) -> _FakeResult:
        self.executed.append((statement, parameters))
        if self.error is not None:
            raise self.error
        return _FakeResult(self.rows.pop(0))

    async def commit(self) -> None:
        self.committed = True


class _FakeFactory:
    def __init__(self, session: _FakeSession) -> None:
        self.session = session

    def __call__(self) -> _FakeSession:
        return self.session


async def test_usage_counter_reserves_atomically_and_warns_at_80_percent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _FakeSession([(800,)])
    warnings: list[dict[str, object]] = []

    class _Logger:
        def warning(self, event: str, **fields: object) -> None:
            warnings.append({"event": event, **fields})

    monkeypatch.setattr("app.search.cohere_usage.get_logger", lambda *_: _Logger())
    factory = cast(async_sessionmaker[AsyncSession], _FakeFactory(session))

    reservation = await reserve_cohere_call(
        factory,
        now=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
    )

    assert reservation.allowed is True
    assert reservation.calls_used == 800
    assert session.committed is True
    assert "ON CONFLICT (month_start) DO UPDATE" in str(_RESERVE_CALL)
    assert warnings == [
        {
            "event": "cohere_monthly_usage_threshold",
            "calls_used": 800,
            "monthly_limit": 1000,
        }
    ]


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([None, (850, 10)], "minute_limit"),
        ([None, (1000, 0)], "monthly_limit"),
    ],
)
async def test_usage_counter_rejects_exhausted_limits(
    rows: list[tuple[int, int] | tuple[int] | None],
    expected: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.search.cohere_usage.get_logger",
        lambda *_: SimpleNamespace(error=lambda *args, **kwargs: None),
    )
    factory = cast(async_sessionmaker[AsyncSession], _FakeFactory(_FakeSession(rows)))

    reservation = await reserve_cohere_call(
        factory,
        now=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
    )

    assert reservation.allowed is False
    assert reservation.status == expected


async def test_usage_counter_fails_closed_when_database_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.search.cohere_usage.get_logger",
        lambda *_: SimpleNamespace(error=lambda *args, **kwargs: None),
    )
    session = _FakeSession([], SQLAlchemyError("test database failure"))
    factory = cast(async_sessionmaker[AsyncSession], _FakeFactory(session))

    reservation = await reserve_cohere_call(factory)

    assert reservation.allowed is False
    assert reservation.status == "database_unavailable"

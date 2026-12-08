from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.chat.models import eligible_models
from app.chat.plan import ChatPlan
from app.chat.response_plans import match_entity
from app.chat.retrieval import prepare_chat_plan
from app.config import Settings
from app.content.snapshot import ContentSnapshot, load_active_snapshot
from app.db.session import create_database_engine
from app.embeddings.client import BgeEmbeddingClient
from app.search.hybrid import InMemoryHybridSearch
from app.search.intent import SmallTalkKind, match_smalltalk
from fastapi import FastAPI, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

CASE_STUDY_MESSAGES = (
    "Helllo",
    "Hello",
    "hello",
    "Hellooo",
    "Hi",
    "hii",
    "hey there",
    "Good morning",
    "thanks",
    "thank you!!",
)
Result = dict[str, Any]


async def load_snapshot_read_only(settings: Settings) -> ContentSnapshot | None:
    engine = create_database_engine(settings)
    if engine is None:
        raise RuntimeError("DATABASE_URL is not configured; cannot load the active snapshot.")
    try:
        async with engine.connect() as connection, connection.begin():
            await connection.execute(text("SET TRANSACTION READ ONLY"))
            async with AsyncSession(bind=connection, expire_on_commit=False) as session:
                snapshot = await load_active_snapshot(session, settings)
        return snapshot
    finally:
        await engine.dispose()


def build_request(settings: Settings, snapshot: ContentSnapshot | None) -> tuple[FastAPI, Request]:
    application = FastAPI()
    application.state.settings = settings
    application.state.active_snapshot = snapshot
    application.state.skip_intent_classifier = True
    application.state.query_embedding_cache = OrderedDict()
    application.state.embedding_client = (
        BgeEmbeddingClient(settings, max_attempts=1) if settings.zit_api_key is not None else None
    )
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/v1/chat/stream",
        "raw_path": b"/api/v1/chat/stream",
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 0),
        "server": ("127.0.0.1", 8000),
        "app": application,
    }
    return application, Request(scope)


def explain_fast_paths(
    plan: ChatPlan,
    smalltalk: SmallTalkKind | None,
    snapshot: ContentSnapshot | None,
) -> list[str]:
    if smalltalk is not None:
        return [f"Whole-message {smalltalk} gate matched; Cohere and search were not called."]
    if snapshot is None:
        return ["The missing-snapshot branch returned before search."]
    if plan.path in {"contact", "apply", "field_lookup"}:
        return [f"Cohere selected a confident fast path: '{plan.path}'."]
    if plan.path == "faq_direct":
        return ["Search selected the top gated FAQ result."]
    if plan.path == "not_sure":
        return ["Search did not pass the relevance gate."]
    return [
        "Cohere scoring is intentionally skipped by this diagnostic script; "
        "the production fast-path decision is not simulated."
    ]


async def explain_one(
    request: Request,
    settings: Settings,
    snapshot: ContentSnapshot | None,
    message: str,
) -> Result:
    smalltalk = match_smalltalk(message)
    entity = match_entity(message, snapshot) if snapshot is not None else None
    plan = await prepare_chat_plan(request, message, snapshot)
    search_ran = "vector" in plan.confidence or "bm25" in plan.confidence

    hits: list[dict[str, object]] = []
    gate: dict[str, object] | None = None
    query_vector: tuple[float, ...] | None = None
    embedding_mode = "not searched"
    if search_ran and snapshot is not None:
        cache_key = hashlib.sha256(message.encode("utf-8")).hexdigest()
        cached_embedding = request.app.state.query_embedding_cache.get(cache_key)
        query_vector = cached_embedding[1] if cached_embedding is not None else None
        if query_vector is not None:
            embedding_mode = "dense vector plus BM25"
        elif settings.zit_api_key is None:
            embedding_mode = "BM25 only; embedding credentials are not configured"
        else:
            embedding_mode = "BM25 only; the embedding service returned no vector"
        search_hits, gate = InMemoryHybridSearch(snapshot).retrieve(
            query_vector,
            message,
            limit=8,
        )
        chunks = {chunk.chunk_key: chunk for chunk in snapshot.chunks}
        hits = [
            {
                "chunk_key": hit.chunk_key,
                "doc_key": hit.doc_key,
                "title": chunks[hit.chunk_key].metadata.get("title", hit.doc_key),
                "rrf_score": round(hit.score, 6),
                "vector_score": round(hit.vector_score, 6),
                "bm25_score": round(hit.bm25_score, 6),
            }
            for hit in search_hits[:5]
        ]

    bm25_threshold = settings.gate_bm25_min_degraded if plan.degraded else settings.gate_bm25_min
    gate_passed: bool | None = None
    if gate is not None:
        best_vector = float(gate["best_vector"])
        best_bm25 = float(gate["best_bm25"])
        gate_passed = not (best_vector < settings.gate_vector_min and best_bm25 < bm25_threshold)

    if plan.answer is not None:
        answer_source = "fixed backend reply"
        final_answer = plan.answer
    else:
        configured_models = eligible_models(settings.llm_models)
        provider_key_available = any(
            (model.provider == "groq" and settings.groq_api_key is not None)
            or (model.provider == "gemini" and settings.google_ai_api_key is not None)
            for model in configured_models
        )
        if configured_models and provider_key_available:
            answer_source = "language model would be called; this script never calls it"
            final_answer = (
                f"A language model would receive {len(plan.hits)} retrieved chunks. "
                "Runtime quota admission is not simulated."
            )
        else:
            answer_source = "capacity fallback would be returned; this script never calls a model"
            final_answer = "Please contact ZIT Admissions for help with this question."

    return {
        "message": message,
        "intents": list(plan.intent),
        "smalltalk_gate": {
            "matched": smalltalk is not None,
            "category": smalltalk,
        },
        "intent_gate": {
            "simulated": False,
            "note": "The diagnostic script does not call Cohere or spend quota.",
        },
        "entity_match": (
            {"key": entity[0], "display_name": entity[1]} if entity is not None else None
        ),
        "pre_fast_path_checks": [
            "rewriter and injection check: not simulated by this script",
            f"active snapshot: {'loaded' if snapshot is not None else 'missing'}",
        ],
        "fast_path_checks": explain_fast_paths(plan, smalltalk, snapshot),
        "search": {
            "ran": search_ran,
            "degraded": plan.degraded if search_ran else None,
            "mode": embedding_mode,
            "gate": gate,
            "vector_threshold": settings.gate_vector_min if search_ran else None,
            "bm25_threshold": bm25_threshold if search_ran else None,
            "gate_passed": gate_passed,
            "top_results": hits,
            "faq_direct_sim": settings.faq_direct_sim,
            "faq_direct_min_margin": settings.faq_direct_min_margin,
            "faq_direct_selected": plan.path == "faq_direct",
        },
        "path": plan.path,
        "answer_source": answer_source,
        "answer": final_answer,
        "snapshot_release_id": snapshot.release_id if snapshot is not None else None,
        "conversation_history_supported": False,
    }


def print_result(result: Result) -> None:
    print(f"Message: {result['message']}")
    print(f"Intents: {result['intents'] or 'none'}")
    print(f"Whole-message small-talk gate: {result['smalltalk_gate']}")
    print(f"Intent gate: {result['intent_gate']}")
    print("Pre-fast-path checks:")
    for check_line in result["pre_fast_path_checks"]:
        print(f"  - {check_line}")
    print("Fast-path checks:")
    for check_line in result["fast_path_checks"]:
        print(f"  - {check_line}")
    search = result["search"]
    print(f"Search ran: {search['ran']}")
    if search["ran"]:
        print(f"Search degraded: {search['degraded']}")
        print(f"Search mode: {search['mode']}")
        print(f"Gate: {search['gate']}")
        print(f"Gate passed: {search['gate_passed']}")
        for hit in search["top_results"]:
            print(f"  - {hit}")
    print(f"Final path: {result['path']}")
    print(f"Answer source: {result['answer_source']}")
    print(f"Answer: {result['answer']}")
    print("Conversation history: unsupported; only the current message is evaluated.")


async def run(args: argparse.Namespace) -> int:
    settings = Settings()
    snapshot = await load_snapshot_read_only(settings)
    application, request = build_request(settings, snapshot)
    try:
        messages = CASE_STUDY_MESSAGES if args.case_study else (args.query,)
        results: list[Result] = [
            await explain_one(request, settings, snapshot, message) for message in messages
        ]
        if args.json:
            print(json.dumps(results if args.case_study else results[0], indent=2))
        else:
            if snapshot is None:
                print("No active content snapshot is loaded.")
            else:
                print(f"Loaded active release {snapshot.release_id} read-only.")
            for index, result in enumerate(results):
                if index:
                    print()
                print_result(result)
    finally:
        client = application.state.embedding_client
        if client is not None:
            await client.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Explain the real chat decision path without calling a language model."
    )
    parser.add_argument("query", nargs="?", help="One visitor message to explain.")
    parser.add_argument(
        "--case-study",
        action="store_true",
        help="Run the ten greeting and small-talk examples from the architecture report.",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    args = parser.parse_args()
    if not args.case_study and not args.query:
        parser.error("provide a query or use --case-study")
    if args.case_study and args.query:
        parser.error("do not combine a query with --case-study")
    try:
        return asyncio.run(run(args))
    except Exception as exc:
        print(f"Could not explain the query: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

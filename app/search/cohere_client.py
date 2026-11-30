from __future__ import annotations

import math
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from app.search.intent import INTENT_DOCUMENTS

_MAX_DOCUMENTS = 100


class CohereIntentError(Exception):
    pass


class IntentScorer(Protocol):
    async def score(self, query: str) -> dict[str, float]: ...


class _RerankResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    index: int
    relevance_score: float


class _RerankResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    results: list[_RerankResult]


class CohereIntentClient:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        timeout_seconds: float,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key
        self._url = f"{base_url.rstrip('/')}/v2/rerank"
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._client = client

    async def score(self, query: str) -> dict[str, float]:
        if not INTENT_DOCUMENTS or len(INTENT_DOCUMENTS) > _MAX_DOCUMENTS:
            raise CohereIntentError("invalid_intent_document_count")
        payload = {
            "model": self._model,
            "query": query,
            "documents": [document for _, document in INTENT_DOCUMENTS],
            "top_n": len(INTENT_DOCUMENTS),
        }
        try:
            if self._client is None:
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await client.post(
                        self._url,
                        headers={"Authorization": f"Bearer {self._api_key}"},
                        json=payload,
                    )
            else:
                response = await self._client.post(
                    self._url,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=payload,
                    timeout=self._timeout_seconds,
                )
            response.raise_for_status()
            body = _RerankResponse.model_validate(response.json())
        except httpx.HTTPError as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            raise CohereIntentError(f"http_error:{status or 'request'}") from exc
        except (ValueError, ValidationError) as exc:
            raise CohereIntentError("invalid_response") from exc

        per_label: dict[str, float] = {}
        seen: set[int] = set()
        for result in body.results:
            if (
                result.index < 0
                or result.index >= len(INTENT_DOCUMENTS)
                or result.index in seen
                or not math.isfinite(result.relevance_score)
                or not 0 <= result.relevance_score <= 1
            ):
                raise CohereIntentError("invalid_score")
            seen.add(result.index)
            label = INTENT_DOCUMENTS[result.index][0]
            per_label[label] = max(per_label.get(label, 0.0), result.relevance_score)
        if len(seen) != len(INTENT_DOCUMENTS):
            raise CohereIntentError("incomplete_results")
        return per_label

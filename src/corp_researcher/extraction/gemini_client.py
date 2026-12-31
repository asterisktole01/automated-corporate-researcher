"""Google Gemini API adapter (Free Tier primary) using httpx."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx
from pydantic import ValidationError

from corp_researcher.extraction.base import LLMProviderError, LLMResult, TModel

GEMINI_ENDPOINT_TMPL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class GeminiClient:
    """Structured JSON client for Google Gemini REST API."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "gemini-3.5-flash-lite",
        http_client: httpx.Client | None = None,
    ) -> None:
        cleaned_key = api_key.strip().strip('"').strip("'").strip()
        if not cleaned_key:
            raise ValueError("GEMINI_API_KEY must be non-empty.")
        self._api_key = cleaned_key
        cleaned_model = model.strip().strip('"').strip("'").strip()
        self._model = cleaned_model.removeprefix("models/")
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=45.0)

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        return self._model

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[TModel],
    ) -> LLMResult[TModel]:
        url = GEMINI_ENDPOINT_TMPL.format(model=self._model)
        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.0,
                "responseMimeType": "application/json",
                "responseJsonSchema": response_schema.model_json_schema(),
            },
        }
        start = time.monotonic()
        try:
            resp = self._client.post(
                url,
                params={"key": self._api_key},
                json=payload,
            )
        except httpx.TimeoutException as exc:
            raise LLMProviderError(f"Gemini request timed out: {exc}", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise LLMProviderError(f"Gemini HTTP error: {exc}", retryable=True) from exc

        latency_ms = int((time.monotonic() - start) * 1000)
        if resp.status_code >= 400:
            raise LLMProviderError(
                f"Gemini API error {resp.status_code}: {resp.text[:300]}",
                status_code=resp.status_code,
                retryable=resp.status_code in RETRYABLE_STATUS_CODES,
            )

        body = resp.json()
        try:
            raw_text = body["candidates"][0]["content"]["parts"][0]["text"]
            parsed = response_schema.model_validate(json.loads(raw_text))
        except (KeyError, IndexError, json.JSONDecodeError, ValidationError) as exc:
            raise LLMProviderError(f"Invalid Gemini structured output: {exc}") from exc

        usage = body.get("usageMetadata", {})
        total_tokens = int(usage.get("totalTokenCount", 0))
        return LLMResult(
            data=parsed,
            provider=self.provider_name,
            model_used=self._model,
            latency_ms=latency_ms,
            total_tokens=total_tokens,
        )

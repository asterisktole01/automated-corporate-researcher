"""OpenAI API adapter (automatic fallback) using httpx and strict JSON Schema outputs."""

from __future__ import annotations

import copy
import json
import time
from typing import Any

import httpx
from pydantic import ValidationError

from corp_researcher.extraction.base import LLMProviderError, LLMResult, TModel

OPENAI_ENDPOINT = "https://api.openai.com/v1/chat/completions"
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def to_openai_strict_schema(raw_schema: dict[str, Any]) -> dict[str, Any]:
    """Transform a Pydantic JSON Schema into OpenAI's ``strict: true`` subset.

    OpenAI Structured Outputs require every ``object`` node to set
    ``additionalProperties: false`` and list all property keys in ``required``,
    with ``default`` metadata stripped.
    """
    schema = copy.deepcopy(raw_schema)

    def _visit(node: Any) -> None:
        if isinstance(node, dict):
            node.pop("default", None)
            if node.get("type") == "object" or "properties" in node:
                props = node.get("properties", {})
                if isinstance(props, dict):
                    node["required"] = list(props.keys())
                    for prop_schema in props.values():
                        _visit(prop_schema)
                node["additionalProperties"] = False
            for key in ("$defs", "definitions"):
                defs = node.get(key)
                if isinstance(defs, dict):
                    for def_schema in defs.values():
                        _visit(def_schema)
            for key in ("items", "anyOf", "allOf", "oneOf"):
                sub = node.get(key)
                if isinstance(sub, list):
                    for item in sub:
                        _visit(item)
                elif isinstance(sub, dict):
                    _visit(sub)

    _visit(schema)
    return schema


class OpenAIClient:
    """Structured JSON Schema client for OpenAI Chat Completions API."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "gpt-4o-mini",
        http_client: httpx.Client | None = None,
    ) -> None:
        cleaned_key = api_key.strip().strip('"').strip("'").strip()
        if not cleaned_key:
            raise ValueError("OPENAI_API_KEY must be non-empty.")
        self._api_key = cleaned_key
        self._model = model.strip().strip('"').strip("'").strip()
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=45.0)

    @property
    def provider_name(self) -> str:
        return "openai"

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
        strict_schema = to_openai_strict_schema(response_schema.model_json_schema())
        payload: dict[str, Any] = {
            "model": self._model,
            "temperature": 0.0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": response_schema.__name__,
                    "strict": True,
                    "schema": strict_schema,
                },
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        start = time.monotonic()
        try:
            resp = self._client.post(
                OPENAI_ENDPOINT,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=payload,
            )
        except httpx.TimeoutException as exc:
            raise LLMProviderError(f"OpenAI request timed out: {exc}", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise LLMProviderError(f"OpenAI HTTP error: {exc}", retryable=True) from exc

        latency_ms = int((time.monotonic() - start) * 1000)
        if resp.status_code >= 400:
            raise LLMProviderError(
                f"OpenAI API error {resp.status_code}: {resp.text[:300]}",
                status_code=resp.status_code,
                retryable=resp.status_code in RETRYABLE_STATUS_CODES,
            )

        body = resp.json()
        try:
            raw_text = body["choices"][0]["message"]["content"]
            parsed = response_schema.model_validate(json.loads(raw_text))
        except (KeyError, IndexError, json.JSONDecodeError, ValidationError) as exc:
            raise LLMProviderError(f"Invalid OpenAI structured output: {exc}") from exc

        usage = body.get("usage", {})
        total_tokens = int(usage.get("total_tokens", 0))
        return LLMResult(
            data=parsed,
            provider=self.provider_name,
            model_used=self._model,
            latency_ms=latency_ms,
            total_tokens=total_tokens,
        )

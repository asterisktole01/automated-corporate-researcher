"""Unit tests for OpenAI strict JSON Schema generation, quote stripping, and failover errors."""

from __future__ import annotations

import json

import httpx
import pytest

from corp_researcher.config import Settings
from corp_researcher.extraction import (
    ExtractedFootnotesPayload,
    ExtractedSctPayload,
    FailoverOrchestrator,
    GeminiClient,
    LLMProviderError,
    OpenAIClient,
)
from corp_researcher.extraction.openai_client import to_openai_strict_schema


def test_to_openai_strict_schema_enforces_required_and_no_additional_props() -> None:
    for model_cls in (ExtractedSctPayload, ExtractedFootnotesPayload):
        strict = to_openai_strict_schema(model_cls.model_json_schema())
        assert strict["additionalProperties"] is False
        assert "rows" in strict.get("required", []) or "flags" in strict.get("required", [])
        for def_node in strict.get("$defs", {}).values():
            assert def_node["additionalProperties"] is False
            assert set(def_node["required"]) == set(def_node["properties"].keys())
            for prop in def_node["properties"].values():
                assert "default" not in prop


def test_openai_client_sends_strict_json_schema_in_request() -> None:
    captured_body: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_body
        captured_body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps({"flags": []})}}],
                "usage": {"total_tokens": 42},
            },
        )

    client = OpenAIClient(
        api_key='"sk-test-quoted"',
        model='"gpt-4o-mini"',
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert client.model_name == "gpt-4o-mini"
    res = client.generate_structured(
        system_prompt="sys",
        user_prompt="{}",
        response_schema=ExtractedFootnotesPayload,
    )
    assert res.data.flags == []
    rf = captured_body["response_format"]
    assert isinstance(rf, dict)
    assert rf["type"] == "json_schema"
    assert rf["json_schema"]["strict"] is True


def test_settings_strips_accidental_wrapping_quotes() -> None:
    cfg = Settings(
        gemini_api_key=' "AIzaTestKey" ',
        gemini_model="'gemini-3.5-flash-lite'",
    )
    assert cfg.gemini_api_key == "AIzaTestKey"
    assert cfg.gemini_model == "gemini-3.5-flash-lite"
    gem = GeminiClient("AIzaTestKey", model="models/gemini-3.5-flash-lite")
    assert gem.model_name == "gemini-3.5-flash-lite"


def test_failover_orchestrator_surfaces_both_errors_when_both_fail() -> None:
    def gemini_fail(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="Gemini quota exceeded")

    def openai_fail(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="Bad OpenAI key")

    primary = GeminiClient(
        "gem-key",
        http_client=httpx.Client(transport=httpx.MockTransport(gemini_fail)),
    )
    fallback = OpenAIClient(
        "oa-key",
        http_client=httpx.Client(transport=httpx.MockTransport(openai_fail)),
    )
    orch = FailoverOrchestrator(primary=primary, fallback=fallback, max_retries=0)

    with pytest.raises(LLMProviderError) as exc_info:
        orch.run_structured(
            system_prompt="sys",
            user_prompt="{}",
            response_schema=ExtractedFootnotesPayload,
        )
    msg = str(exc_info.value)
    assert "Primary (gemini:" in msg
    assert "429" in msg
    assert "Fallback (openai:" in msg
    assert "401" in msg

"""Failover orchestrator & prompt loader for structured LLM extraction."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

import structlog

from corp_researcher.extraction.base import (
    ExtractedFootnotesPayload,
    ExtractedSctPayload,
    LLMClient,
    LLMProviderError,
    LLMResult,
    TModel,
)
from corp_researcher.parsing import NormalizedTable

logger = structlog.get_logger(__name__)

DEFAULT_PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"


def load_prompt(name: str, *, version: str = "v1", prompts_dir: Path | None = None) -> str:
    """Load a versioned markdown prompt template from ``prompts/<version>/<name>.md``."""
    base = prompts_dir or DEFAULT_PROMPTS_DIR
    path = base / version / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"Prompt template not found: {path}")
    return path.read_text(encoding="utf-8")


class FailoverOrchestrator:
    """Runs structured extraction on primary LLM with backoff and automatic fallback."""

    def __init__(
        self,
        primary: LLMClient,
        fallback: LLMClient | None = None,
        *,
        max_retries: int = 2,
        backoff_base_sec: float = 0.5,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._max_retries = max_retries
        self._backoff_base_sec = backoff_base_sec
        self._sleeper = sleeper

    def run_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[TModel],
    ) -> tuple[LLMResult[TModel], bool, str | None]:
        """Execute structured call, returning ``(LLMResult, fallback_used, fallback_reason)``."""
        last_error: LLMProviderError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                result = self._primary.generate_structured(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    response_schema=response_schema,
                )
                return result, False, None
            except LLMProviderError as exc:
                last_error = exc
                logger.warning(
                    "llm_primary_attempt_failed",
                    provider=self._primary.provider_name,
                    attempt=attempt + 1,
                    retryable=exc.retryable,
                    status_code=exc.status_code,
                    error=str(exc),
                )
                if not exc.retryable or attempt >= self._max_retries:
                    break
                self._sleeper(self._backoff_base_sec * (2**attempt))

        assert last_error is not None
        if self._fallback is not None:
            primary_reason = f"{self._primary.provider_name}: {last_error}"
            logger.info(
                "llm_activating_fallback",
                primary=self._primary.provider_name,
                fallback=self._fallback.provider_name,
                reason=primary_reason,
            )
            try:
                result = self._fallback.generate_structured(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    response_schema=response_schema,
                )
                return result, True, primary_reason
            except LLMProviderError as fallback_exc:
                raise LLMProviderError(
                    f"Primary ({primary_reason}) -> Fallback "
                    f"({self._fallback.provider_name}: {fallback_exc})",
                    status_code=fallback_exc.status_code,
                    retryable=fallback_exc.retryable,
                ) from fallback_exc

        raise last_error


def format_sct_user_prompt(table: NormalizedTable) -> str:
    """Serialize a cleaned ``NormalizedTable`` into a compact JSON prompt."""
    payload = {
        "headers": table.headers,
        "rows": table.rows,
        "currency": table.currency,
        "unit_multiplier": table.unit_multiplier,
    }
    return json.dumps(payload, indent=2)


def extract_sct_and_footnotes(
    table: NormalizedTable,
    orchestrator: FailoverOrchestrator,
    *,
    prompt_version: str = "v1",
) -> tuple[ExtractedSctPayload, ExtractedFootnotesPayload, dict[str, object]]:
    """Run SCT mapping and footnote classification, returning payloads + audit info."""
    sct_prompt = load_prompt("sct_mapper", version=prompt_version)
    sct_res, sct_fallback, sct_reason = orchestrator.run_structured(
        system_prompt=sct_prompt,
        user_prompt=format_sct_user_prompt(table),
        response_schema=ExtractedSctPayload,
    )

    total_tokens = sct_res.total_tokens
    total_latency = sct_res.latency_ms
    any_fallback = sct_fallback
    fallback_reason: str | None = sct_reason
    provider_used = sct_res.provider
    model_used = sct_res.model_used

    if table.footnotes:
        fn_prompt = load_prompt("footnote_classifier", version=prompt_version)
        fn_res, fn_fallback, fn_reason = orchestrator.run_structured(
            system_prompt=fn_prompt,
            user_prompt=json.dumps(table.footnotes, indent=2),
            response_schema=ExtractedFootnotesPayload,
        )
        total_tokens += fn_res.total_tokens
        total_latency += fn_res.latency_ms
        any_fallback = any_fallback or fn_fallback
        if fallback_reason is None and fn_reason is not None:
            fallback_reason = fn_reason
        footnotes_payload = fn_res.data
    else:
        footnotes_payload = ExtractedFootnotesPayload(flags=[])

    audit_info: dict[str, object] = {
        "provider": provider_used,
        "model_used": model_used,
        "prompt_version": prompt_version,
        "fallback_used": any_fallback,
        "fallback_reason": fallback_reason,
        "latency_ms": total_latency,
        "total_tokens": total_tokens,
    }
    return sct_res.data, footnotes_payload, audit_info

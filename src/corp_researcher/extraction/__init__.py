"""Structured LLM extraction package."""

from corp_researcher.extraction.base import (
    ExtractedFootnotesPayload,
    ExtractedSctPayload,
    ExtractedSctRow,
    LLMClient,
    LLMProviderError,
    LLMResult,
    TModel,
)
from corp_researcher.extraction.gemini_client import GeminiClient
from corp_researcher.extraction.openai_client import OpenAIClient
from corp_researcher.extraction.orchestrator import (
    FailoverOrchestrator,
    extract_sct_and_footnotes,
    format_sct_user_prompt,
    load_prompt,
)

__all__ = [
    "ExtractedFootnotesPayload",
    "ExtractedSctPayload",
    "ExtractedSctRow",
    "FailoverOrchestrator",
    "GeminiClient",
    "LLMClient",
    "LLMProviderError",
    "LLMResult",
    "OpenAIClient",
    "TModel",
    "extract_sct_and_footnotes",
    "format_sct_user_prompt",
    "load_prompt",
]

"""Provider-agnostic LLM client protocol and structured extraction contracts."""

from __future__ import annotations

from typing import Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from corp_researcher.schemas import FootnoteFlag

TModel = TypeVar("TModel", bound=BaseModel)


class LLMProviderError(Exception):
    """Raised when an LLM provider fails or returns invalid structured output."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class LLMResult[TModel: BaseModel](BaseModel):
    """Structured LLM response with observability metadata."""

    model_config = ConfigDict(frozen=True)

    data: TModel
    provider: str
    model_used: str
    latency_ms: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class ExtractedSctRow(BaseModel):
    """Structured row mapped from a cleaned Summary Compensation Table."""

    model_config = ConfigDict(frozen=True)

    executive_name: str
    title: str
    is_ceo: bool = False
    fiscal_year: int
    salary_raw: str
    bonus_raw: str = "0"
    stock_awards_raw: str = "0"
    option_awards_raw: str | None = None
    non_equity_incentive_raw: str = "0"
    pension_nqdc_raw: str | None = None
    all_other_comp_raw: str = "0"
    reported_total_raw: str


class ExtractedSctPayload(BaseModel):
    """Top-level structured output for SCT column/row mapping."""

    model_config = ConfigDict(frozen=True)

    rows: list[ExtractedSctRow]


class ExtractedFootnotesPayload(BaseModel):
    """Top-level structured output for footnote anomaly classification."""

    model_config = ConfigDict(frozen=True)

    flags: list[FootnoteFlag]


class LLMClient(Protocol):
    """Protocol implemented by all LLM provider adapters."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[TModel],
    ) -> LLMResult[TModel]: ...

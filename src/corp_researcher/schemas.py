"""Canonical Pydantic v2 domain models shared across all pipeline layers.

Money values strictly use ``Decimal`` to avoid floating-point rounding bugs.
"""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class VerificationStatus(StrEnum):
    """Outcome of programmatic verification checks on a compensation row."""

    VERIFIED = "VERIFIED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    FAILED = "FAILED"


class FilingMetadata(BaseModel):
    """Identifying metadata for a public SEC DEF 14A / DEF 14A/A filing."""

    model_config = ConfigDict(frozen=True)

    ticker: str
    cik: str
    company_name: str
    form_type: str
    accession_number: str
    filing_date: date
    edgar_url: str


class FootnoteFlag(BaseModel):
    """Structured anomaly flag extracted from a compensation table footnote."""

    model_config = ConfigDict(frozen=True)

    marker: str
    category: str
    summary: str
    verbatim_quote: str


class CompensationRow(BaseModel):
    """Normalized Summary Compensation Table (SCT) row for one NEO and fiscal year."""

    model_config = ConfigDict(frozen=True)

    executive_name: str
    title: str
    is_ceo: bool = False
    is_partial_year: bool = False
    fiscal_year: int
    currency: str = "USD"
    unit_multiplier: int = Field(default=1, ge=1)

    salary: Decimal = Decimal("0")
    bonus: Decimal = Decimal("0")
    stock_awards: Decimal = Decimal("0")
    option_awards: Decimal | None = None
    non_equity_incentive: Decimal = Decimal("0")
    pension_nqdc: Decimal | None = None
    all_other_comp: Decimal = Decimal("0")
    reported_total: Decimal

    recomputed_total: Decimal | None = None
    granted_pay: Decimal | None = None

    status: VerificationStatus = VerificationStatus.NEEDS_REVIEW
    flag_reasons: list[str] = Field(default_factory=list)
    footnotes: list[FootnoteFlag] = Field(default_factory=list)


class AuditMetadata(BaseModel):
    """Observability and provenance record for a single extraction run."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    created_at: datetime
    provider: str
    model_used: str
    prompt_version: str
    fallback_used: bool = False
    fallback_reason: str | None = None
    ixbrl_peo_total: Decimal | None = None
    ixbrl_reconciled: bool | None = None
    latency_ms: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)

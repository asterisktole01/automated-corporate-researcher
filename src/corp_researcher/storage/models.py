"""SQLModel persistence models for cached extraction runs."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlmodel import Field, SQLModel


class ExtractionRunRecord(SQLModel, table=True):
    """Cached extraction run keyed by (cik, accession_number, prompt_version)."""

    __tablename__ = "extraction_runs"

    id: int | None = Field(default=None, primary_key=True)
    run_id: str = Field(index=True, unique=True)
    ticker: str = Field(index=True)
    cik: str = Field(index=True)
    accession_number: str = Field(index=True)
    prompt_version: str = Field(index=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    filing_json: str
    rows_json: str
    audit_json: str

"""Unit tests for SQLite/Postgres Repository caching and run retrieval."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from corp_researcher.schemas import (
    AuditMetadata,
    CompensationRow,
    FilingMetadata,
    VerificationStatus,
)
from corp_researcher.storage import Repository, normalize_database_url


def _sample_data() -> tuple[FilingMetadata, list[CompensationRow], AuditMetadata]:
    filing = FilingMetadata(
        ticker="AAPL",
        cik="0000320193",
        company_name="Apple Inc.",
        form_type="DEF 14A",
        accession_number="0000320193-26-000010",
        filing_date=date(2026, 1, 15),
        edgar_url="https://www.sec.gov/Archives/edgar/data/320193/000032019326000010/aapl.htm",
    )
    rows = [
        CompensationRow(
            executive_name="Tim Cook",
            title="Chief Executive Officer",
            is_ceo=True,
            fiscal_year=2025,
            salary=Decimal("3000000"),
            stock_awards=Decimal("58000000"),
            non_equity_incentive=Decimal("12000000"),
            all_other_comp=Decimal("1500000"),
            reported_total=Decimal("74500000"),
            recomputed_total=Decimal("74500000"),
            granted_pay=Decimal("73000000"),
            status=VerificationStatus.VERIFIED,
        )
    ]
    audit = AuditMetadata(
        run_id="run-001",
        created_at=datetime(2026, 12, 30, 12, 0, tzinfo=UTC),
        provider="gemini",
        model_used="gemini-2.5-flash",
        prompt_version="v1",
        fallback_used=False,
        ixbrl_peo_total=Decimal("74500000"),
        ixbrl_reconciled=True,
        latency_ms=420,
        total_tokens=900,
    )
    return filing, rows, audit


def test_repository_save_and_cache_hit() -> None:
    repo = Repository("sqlite:///:memory:")
    repo.init_db()

    filing, rows, audit = _sample_data()
    assert (
        repo.get_cached_run(
            cik=filing.cik,
            accession_number=filing.accession_number,
            prompt_version="v1",
        )
        is None
    )

    repo.save_run(filing=filing, rows=rows, audit=audit)
    cached = repo.get_cached_run(
        cik=filing.cik,
        accession_number=filing.accession_number,
        prompt_version="v1",
    )
    assert cached is not None
    assert cached.filing.ticker == "AAPL"
    assert cached.rows[0].executive_name == "Tim Cook"
    assert cached.audit.run_id == "run-001"

    by_id = repo.get_run("run-001")
    assert by_id is not None
    assert len(repo.list_runs()) == 1


def test_normalize_database_url_encodes_password_and_strips_quotes() -> None:
    raw = '  "postgresql://postgres.ref:p@ss#word!@aws-0.pooler.supabase.com:5432/postgres"  '
    normalized = normalize_database_url(raw)
    assert normalized == (
        "postgresql+psycopg://postgres.ref:p%40ss%23word%21@aws-0.pooler.supabase.com:5432/postgres"
    )

"""Baseline smoke tests for canonical schemas and configuration."""

from decimal import Decimal

from corp_researcher.config import Settings
from corp_researcher.schemas import CompensationRow, VerificationStatus


def test_compensation_row_uses_decimal_and_defaults() -> None:
    row = CompensationRow(
        executive_name="Jane Doe",
        title="Chief Executive Officer",
        is_ceo=True,
        fiscal_year=2025,
        salary=Decimal("1000000"),
        stock_awards=Decimal("5000000"),
        reported_total=Decimal("6000000"),
    )

    assert row.status is VerificationStatus.NEEDS_REVIEW
    assert row.currency == "USD"
    assert row.unit_multiplier == 1
    assert isinstance(row.salary, Decimal)
    assert row.reported_total == Decimal("6000000")


def test_settings_rate_limit_default_within_sec_fair_access() -> None:
    settings = Settings()
    assert 1 <= settings.sec_rate_limit_rps <= 10
    assert settings.database_url.startswith("sqlite:")

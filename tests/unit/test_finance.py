"""Unit tests for pure-Python Granted Pay and YoY delta calculations."""

from decimal import Decimal

from corp_researcher.finance import (
    compute_granted_pay,
    compute_yoy_delta_pct,
    enrich_with_granted_pay,
)
from corp_researcher.schemas import CompensationRow


def test_compute_granted_pay_excludes_pension_and_all_other_comp() -> None:
    row = CompensationRow(
        executive_name="Alice Mercer",
        title="CEO",
        is_ceo=True,
        fiscal_year=2025,
        salary=Decimal("1200000"),
        bonus=Decimal("100000"),
        stock_awards=Decimal("6500000"),
        option_awards=Decimal("1000000"),
        non_equity_incentive=Decimal("1800000"),
        pension_nqdc=Decimal("50000"),
        all_other_comp=Decimal("45000"),
        reported_total=Decimal("10695000"),
    )
    assert compute_granted_pay(row) == Decimal("10600000")
    enriched = enrich_with_granted_pay([row])
    assert enriched[0].granted_pay == Decimal("10600000")


def test_compute_yoy_delta_pct() -> None:
    assert compute_yoy_delta_pct(Decimal("125"), Decimal("100")) == Decimal("25.00")
    assert compute_yoy_delta_pct(Decimal("100"), Decimal("0")) is None

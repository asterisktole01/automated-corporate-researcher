"""Unit tests for pure-Python verification invariants and confidence routing."""

from decimal import Decimal

from corp_researcher.schemas import CompensationRow, FootnoteFlag, VerificationStatus
from corp_researcher.verification import verify_compensation_row


def _base_ceo_row(**overrides: object) -> CompensationRow:
    defaults: dict[str, object] = {
        "executive_name": "Alice Mercer",
        "title": "Chief Executive Officer",
        "is_ceo": True,
        "fiscal_year": 2025,
        "salary": Decimal("1200000"),
        "bonus": Decimal("0"),
        "stock_awards": Decimal("6500000"),
        "option_awards": Decimal("1000000"),
        "non_equity_incentive": Decimal("1800000"),
        "pension_nqdc": Decimal("50000"),
        "all_other_comp": Decimal("45000"),
        "reported_total": Decimal("10595000"),
    }
    defaults.update(overrides)
    return CompensationRow(**defaults)  # type: ignore[arg-type]


def test_verified_when_sum_and_ixbrl_match() -> None:
    row = verify_compensation_row(_base_ceo_row(), ixbrl_peo_total=Decimal("10595000"))
    assert row.status is VerificationStatus.VERIFIED
    assert row.recomputed_total == Decimal("10595000")
    assert row.flag_reasons == []


def test_rounding_within_one_dollar_passes() -> None:
    row = verify_compensation_row(_base_ceo_row(reported_total=Decimal("10595001")))
    assert row.status is VerificationStatus.VERIFIED


def test_thousands_rounding_within_two_passes() -> None:
    row = verify_compensation_row(
        _base_ceo_row(
            unit_multiplier=1000,
            salary=Decimal("1200"),
            bonus=Decimal("0"),
            stock_awards=Decimal("6500"),
            option_awards=Decimal("1000"),
            non_equity_incentive=Decimal("1800"),
            pension_nqdc=Decimal("50"),
            all_other_comp=Decimal("45"),
            reported_total=Decimal("10597"),
        ),
        ixbrl_peo_total=Decimal("10597000"),
    )
    assert row.status is VerificationStatus.VERIFIED


def test_horizontal_sum_mismatch_routes_to_failed() -> None:
    row = verify_compensation_row(_base_ceo_row(reported_total=Decimal("9999999")))
    assert row.status is VerificationStatus.FAILED
    assert any("horizontal_sum_mismatch" in r for r in row.flag_reasons)


def test_ixbrl_mismatch_routes_to_needs_review() -> None:
    row = verify_compensation_row(_base_ceo_row(), ixbrl_peo_total=Decimal("12000000"))
    assert row.status is VerificationStatus.NEEDS_REVIEW
    assert any("ixbrl_peo_mismatch" in r for r in row.flag_reasons)


def test_low_ceo_salary_without_one_dollar_footnote_flagged() -> None:
    row = verify_compensation_row(
        _base_ceo_row(
            salary=Decimal("1200"),
            reported_total=Decimal("9396200"),
        )
    )
    assert row.status is VerificationStatus.NEEDS_REVIEW
    assert any("unit_sanity_low_ceo_salary" in r for r in row.flag_reasons)


def test_partial_year_and_footnote_anomaly_flagged() -> None:
    fn = FootnoteFlag(
        marker="1",
        category="retention",
        summary="One-time retention grant",
        verbatim_quote="Includes a one-time retention grant of $2,000,000.",
    )
    row = verify_compensation_row(
        _base_ceo_row(is_partial_year=True, footnotes=[fn]),
        yoy_delta_pct=Decimal("42.50"),
    )
    assert row.status is VerificationStatus.NEEDS_REVIEW
    assert "partial_year_or_co_ceo_role" in row.flag_reasons
    assert "footnote_anomaly:1" in row.flag_reasons
    assert "yoy_spike_pct:42.50" in row.flag_reasons

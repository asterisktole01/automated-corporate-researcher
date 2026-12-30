"""Unit tests for multi-tab openpyxl Excel workbook generation."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook

from corp_researcher.export import build_compensation_workbook
from corp_researcher.schemas import (
    AuditMetadata,
    CompensationRow,
    FilingMetadata,
    FootnoteFlag,
    VerificationStatus,
)


def test_build_compensation_workbook_creates_four_tabs_with_formulas() -> None:
    filing = FilingMetadata(
        ticker="ACME",
        cik="0000012345",
        company_name="Acme Corp",
        form_type="DEF 14A",
        accession_number="0000012345-26-000001",
        filing_date=date(2026, 3, 1),
        edgar_url="https://www.sec.gov/example.htm",
    )
    rows = [
        CompensationRow(
            executive_name="Jane Doe",
            title="CEO",
            is_ceo=True,
            fiscal_year=2025,
            salary=Decimal("1000000"),
            bonus=Decimal("0"),
            stock_awards=Decimal("4000000"),
            option_awards=Decimal("500000"),
            non_equity_incentive=Decimal("1200000"),
            pension_nqdc=Decimal("50000"),
            all_other_comp=Decimal("25000"),
            reported_total=Decimal("6775000"),
            recomputed_total=Decimal("6775000"),
            granted_pay=Decimal("6700000"),
            status=VerificationStatus.VERIFIED,
        ),
        CompensationRow(
            executive_name="John Smith",
            title="CFO",
            is_ceo=False,
            fiscal_year=2025,
            salary=Decimal("600000"),
            bonus=Decimal("250000"),
            stock_awards=Decimal("1500000"),
            non_equity_incentive=Decimal("500000"),
            all_other_comp=Decimal("400000"),
            reported_total=Decimal("3250000"),
            recomputed_total=Decimal("3250000"),
            granted_pay=Decimal("2850000"),
            status=VerificationStatus.NEEDS_REVIEW,
            flag_reasons=["footnote_anomaly:1"],
            footnotes=[
                FootnoteFlag(
                    marker="1",
                    category="sign-on",
                    summary="Sign-on bonus",
                    verbatim_quote="Includes $250,000 sign-on bonus.",
                )
            ],
        ),
    ]
    audit = AuditMetadata(
        run_id="run-xyz",
        created_at=datetime(2026, 12, 30, 12, 0, tzinfo=UTC),
        provider="gemini",
        model_used="gemini-2.5-flash",
        prompt_version="v1",
        fallback_used=False,
    )

    xlsx_bytes = build_compensation_workbook(filing=filing, rows=rows, audit=audit)
    wb = load_workbook(BytesIO(xlsx_bytes), data_only=False)

    assert wb.sheetnames == ["Summary_Comp", "Granted_Pay", "Flags_&_Review", "Audit_Trail"]
    assert wb["Summary_Comp"]["O2"].value == "=SUM(G2:M2)"
    assert wb["Summary_Comp"]["P2"].value == "=O2-N2"
    assert wb["Summary_Comp"]["Q2"].value == "VERIFIED"
    assert wb["Granted_Pay"]["H2"].value == "=SUM(C2:G2)"
    assert wb["Flags_&_Review"]["A2"].value == "John Smith"
    assert wb["Audit_Trail"]["B2"].value == "run-xyz"
    assert wb["Audit_Trail"]["B3"].value == "ACME"

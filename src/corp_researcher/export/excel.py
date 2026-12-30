"""Audit-ready multi-tab Excel workbook exporter using openpyxl."""

from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from corp_researcher.schemas import (
    AuditMetadata,
    CompensationRow,
    FilingMetadata,
    VerificationStatus,
)

_HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
_HEADER_FONT = Font(color="FFFFFF", bold=True)
_STATUS_FILLS = {
    VerificationStatus.VERIFIED: PatternFill(
        start_color="E2EFDA", end_color="E2EFDA", fill_type="solid"
    ),
    VerificationStatus.NEEDS_REVIEW: PatternFill(
        start_color="FFF2CC", end_color="FFF2CC", fill_type="solid"
    ),
    VerificationStatus.FAILED: PatternFill(
        start_color="FCE4D6", end_color="FCE4D6", fill_type="solid"
    ),
}
_MONEY_FMT = "#,##0"


def _style_header_row(ws: object, num_cols: int) -> None:
    from openpyxl.worksheet.worksheet import Worksheet

    assert isinstance(ws, Worksheet)
    for col_idx in range(1, num_cols + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT


def build_compensation_workbook(
    *,
    filing: FilingMetadata,
    rows: list[CompensationRow],
    audit: AuditMetadata,
) -> bytes:
    """Build a 4-tab audit-ready ``.xlsx`` workbook and return its raw bytes."""
    wb = Workbook()

    # 1. Summary_Comp
    ws_sct = wb.active
    assert ws_sct is not None
    ws_sct.title = "Summary_Comp"
    sct_headers = [
        "Executive",
        "Title",
        "CEO",
        "Year",
        "Currency",
        "Unit",
        "Salary",
        "Bonus",
        "Stock Awards",
        "Option Awards",
        "Non-Equity Incentive",
        "Pension / NQDC",
        "All Other Comp",
        "Reported Total",
        "Recomputed Total",
        "Variance",
        "Status",
    ]
    ws_sct.append(sct_headers)
    _style_header_row(ws_sct, len(sct_headers))

    for idx, r in enumerate(rows, start=2):
        ws_sct.append(
            [
                r.executive_name,
                r.title,
                "Yes" if r.is_ceo else "No",
                r.fiscal_year,
                r.currency,
                r.unit_multiplier,
                float(r.salary),
                float(r.bonus),
                float(r.stock_awards),
                float(r.option_awards or 0),
                float(r.non_equity_incentive),
                float(r.pension_nqdc or 0),
                float(r.all_other_comp),
                float(r.reported_total),
                f"=SUM(G{idx}:M{idx})",
                f"=O{idx}-N{idx}",
                r.status.value,
            ]
        )
        for col_idx in range(7, 17):
            ws_sct.cell(row=idx, column=col_idx).number_format = _MONEY_FMT
        ws_sct.cell(row=idx, column=17).fill = _STATUS_FILLS[r.status]

    # 2. Granted_Pay
    ws_gp = wb.create_sheet("Granted_Pay")
    gp_headers = [
        "Executive",
        "Year",
        "Salary",
        "Bonus",
        "Stock Awards",
        "Option Awards",
        "Non-Equity Incentive",
        "Granted Pay",
        "Excluded (Pension + All Other)",
    ]
    ws_gp.append(gp_headers)
    _style_header_row(ws_gp, len(gp_headers))

    for idx, r in enumerate(rows, start=2):
        excluded = (r.pension_nqdc or 0) + r.all_other_comp
        ws_gp.append(
            [
                r.executive_name,
                r.fiscal_year,
                float(r.salary),
                float(r.bonus),
                float(r.stock_awards),
                float(r.option_awards or 0),
                float(r.non_equity_incentive),
                f"=SUM(C{idx}:G{idx})",
                float(excluded),
            ]
        )
        for col_idx in range(3, 10):
            ws_gp.cell(row=idx, column=col_idx).number_format = _MONEY_FMT

    # 3. Flags_&_Review
    ws_flags = wb.create_sheet("Flags_&_Review")
    flag_headers = ["Executive", "Year", "Status", "Flag Reasons", "Footnote Citations"]
    ws_flags.append(flag_headers)
    _style_header_row(ws_flags, len(flag_headers))

    for r in rows:
        if r.status is VerificationStatus.VERIFIED and not r.flag_reasons and not r.footnotes:
            continue
        citations = " | ".join(
            f"({fn.marker}) [{fn.category}] {fn.verbatim_quote}" for fn in r.footnotes
        )
        ws_flags.append(
            [
                r.executive_name,
                r.fiscal_year,
                r.status.value,
                ", ".join(r.flag_reasons),
                citations,
            ]
        )

    # 4. Audit_Trail
    ws_audit = wb.create_sheet("Audit_Trail")
    ws_audit.append(["Field", "Value"])
    _style_header_row(ws_audit, 2)
    audit_rows = [
        ("Run ID", audit.run_id),
        ("Ticker", filing.ticker),
        ("CIK", filing.cik),
        ("Company Name", filing.company_name),
        ("Form Type", filing.form_type),
        ("Accession Number", filing.accession_number),
        ("Filing Date", filing.filing_date.isoformat()),
        ("SEC EDGAR URL", filing.edgar_url),
        ("iXBRL PEO Total", str(audit.ixbrl_peo_total or "N/A")),
        ("iXBRL Reconciled", str(audit.ixbrl_reconciled)),
        ("LLM Provider", audit.provider),
        ("Model Used", audit.model_used),
        ("Fallback Used", str(audit.fallback_used)),
        ("Prompt Version", audit.prompt_version),
        ("Latency (ms)", audit.latency_ms),
        ("Total Tokens", audit.total_tokens),
        ("Created At (UTC)", audit.created_at.isoformat()),
    ]
    for k, v in audit_rows:
        ws_audit.append([k, v])

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()

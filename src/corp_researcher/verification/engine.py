"""Pure-Python verification engine for extracted compensation rows.

Enforces layer boundaries: strictly ``Decimal`` arithmetic, zero LLM/HTTP/DB imports.
"""

from __future__ import annotations

from decimal import Decimal

from corp_researcher.schemas import CompensationRow, VerificationStatus

ANOMALY_KEYWORDS = ("retention", "severance", "sign-on", "sign on", "restated", "discretionary")
DOLLAR_ONE_SALARY_PHRASES = ("$1 salary", "$1.00 salary", "one dollar salary")


def compute_row_sum(row: CompensationRow) -> Decimal:
    """Sum all compensation components for a single Summary Compensation Table row."""
    return (
        row.salary
        + row.bonus
        + row.stock_awards
        + (row.option_awards or Decimal("0"))
        + row.non_equity_incentive
        + (row.pension_nqdc or Decimal("0"))
        + row.all_other_comp
    )


def verify_compensation_row(
    row: CompensationRow,
    *,
    ixbrl_peo_total: Decimal | None = None,
    yoy_delta_pct: Decimal | None = None,
    yoy_spike_threshold_pct: Decimal = Decimal("25"),
) -> CompensationRow:
    """Run deterministic invariants and route row to VERIFIED / NEEDS_REVIEW / FAILED."""
    recomputed = compute_row_sum(row)
    tolerance = Decimal("2") if row.unit_multiplier >= 1000 else Decimal("1")
    sum_diff = abs(recomputed - row.reported_total)

    flags: list[str] = list(row.flag_reasons)
    hard_fail = False

    if sum_diff > tolerance:
        hard_fail = True
        flags.append(
            f"horizontal_sum_mismatch: recomputed={recomputed} reported={row.reported_total}"
        )

    if row.is_ceo and ixbrl_peo_total is not None:
        scaled_reported = row.reported_total * Decimal(row.unit_multiplier)
        if abs(scaled_reported - ixbrl_peo_total) > Decimal(row.unit_multiplier):
            flags.append(f"ixbrl_peo_mismatch: sct={scaled_reported} ixbrl_pvp={ixbrl_peo_total}")

    if row.is_ceo and row.unit_multiplier == 1 and Decimal("0") < row.salary < Decimal("10000"):
        footnote_blob = " ".join(f"{f.summary} {f.verbatim_quote}".lower() for f in row.footnotes)
        if not any(phrase in footnote_blob for phrase in DOLLAR_ONE_SALARY_PHRASES):
            flags.append(f"unit_sanity_low_ceo_salary: salary={row.salary}")

    if row.is_partial_year:
        flags.append("partial_year_or_co_ceo_role")

    for fn in row.footnotes:
        text_blob = f"{fn.category} {fn.summary} {fn.verbatim_quote}".lower()
        if any(kw in text_blob for kw in ANOMALY_KEYWORDS):
            flags.append(f"footnote_anomaly:{fn.marker}")

    if yoy_delta_pct is not None and abs(yoy_delta_pct) > yoy_spike_threshold_pct:
        flags.append(f"yoy_spike_pct:{yoy_delta_pct}")

    deduped_flags = list(dict.fromkeys(flags))
    if hard_fail:
        status = VerificationStatus.FAILED
    elif deduped_flags:
        status = VerificationStatus.NEEDS_REVIEW
    else:
        status = VerificationStatus.VERIFIED

    return row.model_copy(
        update={
            "recomputed_total": recomputed,
            "status": status,
            "flag_reasons": deduped_flags,
        }
    )

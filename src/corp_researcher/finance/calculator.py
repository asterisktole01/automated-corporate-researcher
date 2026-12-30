"""Pure-Python financial calculations for executive compensation.

Computes Glass Lewis-style Granted Pay and Year-over-Year (YoY) deltas
using ``Decimal`` arithmetic only.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from corp_researcher.schemas import CompensationRow


def compute_granted_pay(row: CompensationRow) -> Decimal:
    """Compute Granted Pay = Base Salary + Bonus + STI + Grant-Date Equity.

    Excludes ``pension_nqdc`` and ``all_other_comp`` (e.g., severance, perks).
    """
    return (
        row.salary
        + row.bonus
        + row.non_equity_incentive
        + row.stock_awards
        + (row.option_awards or Decimal("0"))
    )


def compute_yoy_delta_pct(current: Decimal, previous: Decimal) -> Decimal | None:
    """Return percentage change from ``previous`` to ``current``, or None if previous <= 0."""
    if previous <= Decimal("0"):
        return None
    pct = ((current - previous) / previous) * Decimal("100")
    return pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def enrich_with_granted_pay(rows: list[CompensationRow]) -> list[CompensationRow]:
    """Return copies of ``rows`` with ``granted_pay`` populated."""
    return [row.model_copy(update={"granted_pay": compute_granted_pay(row)}) for row in rows]

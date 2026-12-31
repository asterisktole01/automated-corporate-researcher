"""Inline XBRL (iXBRL) Pay Versus Performance (PvP) tag extractor.

Extracts ``ecd:PeoTotalSummaryCompTableAmt`` and
``ecd:NonPeoNeoAvgSummaryCompTableAmt`` from SEC DEF 14A HTML filings
as an independent ground-truth anchor for CEO Summary Compensation totals.
"""

from __future__ import annotations

import re
import warnings
from decimal import Decimal, InvalidOperation

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from pydantic import BaseModel, ConfigDict

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)


class IxbrlPvpAnchors(BaseModel):
    """Extracted Pay Versus Performance iXBRL anchor totals."""

    model_config = ConfigDict(frozen=True)

    peo_sct_total: Decimal | None = None
    non_peo_neo_avg_sct_total: Decimal | None = None


def _parse_ixbrl_numeric(raw_text: str, *, scale: str | None, sign: str | None) -> Decimal | None:
    cleaned = re.sub(r"[,$\s]", "", raw_text).strip()
    if not cleaned or cleaned in {"—", "-", "–"}:
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None

    if scale is not None:
        try:
            exp = int(scale)
            if exp != 0:
                value *= Decimal(10) ** exp
        except ValueError:
            pass

    if sign == "-":
        value = -abs(value)
    return value


def extract_pvp_ixbrl_anchors(html: str) -> IxbrlPvpAnchors:
    """Extract PEO and non-PEO NEO SCT totals from iXBRL ``ix:nonFraction`` tags.

    When multiple fiscal years are tagged in the PvP table, the first
    (most recent) valid value in document order is returned.
    """
    soup = BeautifulSoup(html, "lxml")
    peo_total: Decimal | None = None
    non_peo_avg: Decimal | None = None

    for tag in soup.find_all(re.compile(r"nonfraction$", re.IGNORECASE)):
        name = str(tag.get("name", ""))
        lowered = name.lower()
        if "peototalsummarycomptableamt" in lowered and "nonpeo" not in lowered:
            if peo_total is None:
                peo_total = _parse_ixbrl_numeric(
                    tag.get_text(" ", strip=True),
                    scale=tag.get("scale"),  # type: ignore[arg-type]
                    sign=tag.get("sign"),  # type: ignore[arg-type]
                )
        elif "nonpeoneoavgsummarycomptableamt" in lowered and non_peo_avg is None:
            non_peo_avg = _parse_ixbrl_numeric(
                tag.get_text(" ", strip=True),
                scale=tag.get("scale"),  # type: ignore[arg-type]
                sign=tag.get("sign"),  # type: ignore[arg-type]
            )

        if peo_total is not None and non_peo_avg is not None:
            break

    return IxbrlPvpAnchors(
        peo_sct_total=peo_total,
        non_peo_neo_avg_sct_total=non_peo_avg,
    )

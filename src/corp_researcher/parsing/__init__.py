"""Deterministic HTML and filing parser package."""

from corp_researcher.parsing.ixbrl import IxbrlPvpAnchors, extract_pvp_ixbrl_anchors
from corp_researcher.parsing.tables import (
    ImageTableDetectedError,
    NormalizedTable,
    NumericParseError,
    ParsingError,
    detect_image_compensation_table,
    detect_unit_and_currency,
    extract_linked_footnotes,
    is_partial_year_role,
    normalize_html_table,
    parse_money_cell,
    score_sct_candidate,
    select_best_sct_table,
)

__all__ = [
    "ImageTableDetectedError",
    "IxbrlPvpAnchors",
    "NormalizedTable",
    "NumericParseError",
    "ParsingError",
    "detect_image_compensation_table",
    "detect_unit_and_currency",
    "extract_linked_footnotes",
    "extract_pvp_ixbrl_anchors",
    "is_partial_year_role",
    "normalize_html_table",
    "parse_money_cell",
    "score_sct_candidate",
    "select_best_sct_table",
]

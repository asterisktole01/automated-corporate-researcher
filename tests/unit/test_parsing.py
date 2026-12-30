"""Unit tests for deterministic HTML parsing against all 7 DEF 14A edge-case fixtures."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from corp_researcher.parsing import (
    ImageTableDetectedError,
    NumericParseError,
    ParsingError,
    detect_unit_and_currency,
    is_partial_year_role,
    parse_money_cell,
    select_best_sct_table,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


def _load_fixture(name: str) -> str:
    return (FIXTURES_DIR / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("$1,200,000", Decimal("1200000")),
        ("($50,000)", Decimal("-50000")),
        ("—", Decimal("0")),
        ("-", Decimal("0")),
        ("$—", Decimal("0")),
        ("N/A", Decimal("0")),
        ("", Decimal("0")),
        ("500,000 (a)", Decimal("500000")),
        ("CAD 1,100", Decimal("1100")),
    ],
)
def test_parse_money_cell_valid_cases(raw: str, expected: Decimal) -> None:
    assert parse_money_cell(raw) == expected


def test_parse_money_cell_rejects_unparseable_text() -> None:
    with pytest.raises(NumericParseError):
        parse_money_cell("TBD")


def test_detect_unit_and_currency() -> None:
    assert detect_unit_and_currency("Amounts in thousands of Canadian dollars (CAD)") == (
        1000,
        "CAD",
    )
    assert detect_unit_and_currency("(in millions, EUR)") == (1_000_000, "EUR")
    assert detect_unit_and_currency("Summary Compensation Table ($)") == (1, "USD")


def test_fixture_01_spacer_and_colspan() -> None:
    table = select_best_sct_table(_load_fixture("01_spacer_colspan.html"))
    assert "Name and Principal Position" in table.headers[0]
    assert len(table.rows) == 2
    # Currency spacer columns merged into numeric cells
    assert table.rows[0][2] == "$1,200,000"
    assert parse_money_cell(table.rows[0][-1]) == Decimal("10595000")


def test_fixture_02_ignores_decoy_realized_pay_table() -> None:
    table = select_best_sct_table(_load_fixture("02_decoy_table.html"))
    assert "Salary" in table.headers
    assert "Realized Salary" not in table.headers
    assert parse_money_cell(table.rows[0][-1]) == Decimal("9625000")


def test_fixture_03_links_footnotes() -> None:
    table = select_best_sct_table(_load_fixture("03_footnote_heavy.html"))
    assert {"1", "2", "a"} <= set(table.footnotes.keys())
    assert "retention grant" in table.footnotes["1"].lower()
    assert "severance" in table.footnotes["2"].lower()
    assert "sign-on bonus" in table.footnotes["a"].lower()


def test_fixture_04_midyear_ceo_roles_detected() -> None:
    table = select_best_sct_table(_load_fixture("04_midyear_ceo.html"))
    assert len(table.rows) == 2
    assert is_partial_year_role(table.rows[0][0]) is True
    assert is_partial_year_role(table.rows[1][0]) is True


def test_fixture_05_dash_blank_zeros() -> None:
    table = select_best_sct_table(_load_fixture("05_dash_blank_zeros.html"))
    row = table.rows[0]
    # Bonus, Option Awards, Non-Equity, Pension, All Other are all zero representations
    assert parse_money_cell(row[3]) == Decimal("0")
    assert parse_money_cell(row[5]) == Decimal("0")
    assert parse_money_cell(row[6]) == Decimal("0")
    assert parse_money_cell(row[7]) == Decimal("0")
    assert parse_money_cell(row[8]) == Decimal("0")
    assert parse_money_cell(row[9]) == Decimal("3200000")


def test_fixture_06_thousands_cad() -> None:
    table = select_best_sct_table(_load_fixture("06_thousands_cad.html"))
    assert table.unit_multiplier == 1000
    assert table.currency == "CAD"
    assert parse_money_cell(table.rows[0][2]) * table.unit_multiplier == Decimal("1100000")


def test_fixture_07_src_two_year_abbreviated_table() -> None:
    table = select_best_sct_table(_load_fixture("07_src_two_year.html"))
    assert len(table.rows) == 2
    assert "Option Awards" not in table.headers
    assert parse_money_cell(table.rows[0][-1]) == Decimal("785000")


def test_select_best_sct_table_raises_when_no_tables() -> None:
    with pytest.raises(ParsingError, match="No HTML tables"):
        select_best_sct_table("<html><body><p>Empty filing</p></body></html>")


def test_fixture_08_image_embedded_table_raises_image_detected() -> None:
    with pytest.raises(ImageTableDetectedError, match="image_based_table_detected"):
        select_best_sct_table(_load_fixture("08_image_embedded_table.html"))


def test_fixture_09_nonstandard_title_matches_item_402_headers() -> None:
    table = select_best_sct_table(_load_fixture("09_nonstandard_title.html"))
    assert table.score >= 50
    assert "Jordan Lee" in table.rows[0][0]
    assert parse_money_cell(table.rows[0][-1]) == Decimal("6285000")


def test_real_aapl_summary_compensation_table() -> None:
    table = select_best_sct_table(_load_fixture("real_aapl.html"))
    assert table.score >= 100
    assert "Name and Principal Position" in table.headers[0]
    assert "Total ($)" in table.headers[-1]
    assert len(table.rows) >= 1

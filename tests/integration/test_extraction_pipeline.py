"""Offline integration tests for LLM extraction, failover, verification, and Granted Pay."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import httpx

from corp_researcher.extraction import (
    ExtractedFootnotesPayload,
    ExtractedSctPayload,
    FailoverOrchestrator,
    GeminiClient,
    OpenAIClient,
    extract_sct_and_footnotes,
)
from corp_researcher.finance import compute_granted_pay
from corp_researcher.parsing import is_partial_year_role, parse_money_cell, select_best_sct_table
from corp_researcher.schemas import CompensationRow, VerificationStatus
from corp_researcher.verification import verify_compensation_row

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


def test_gemini_429_triggers_openai_fallback_and_verifies_row() -> None:
    """Simulate Gemini 429 rate-limit -> automatic OpenAI fallback -> pure-Python verification."""
    html = (FIXTURES_DIR / "03_footnote_heavy.html").read_text(encoding="utf-8")
    table = select_best_sct_table(html)

    def gemini_429(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="Resource exhausted")

    sct_json = json.dumps(
        {
            "rows": [
                {
                    "executive_name": "Elena Rostova",
                    "title": "Chief Financial Officer",
                    "is_ceo": False,
                    "fiscal_year": 2025,
                    "salary_raw": "750,000",
                    "bonus_raw": "500,000",
                    "stock_awards_raw": "3,500,000",
                    "option_awards_raw": "—",
                    "non_equity_incentive_raw": "900,000",
                    "pension_nqdc_raw": None,
                    "all_other_comp_raw": "1,250,000",
                    "reported_total_raw": "6,900,000",
                }
            ]
        }
    )
    fn_json = json.dumps(
        {
            "flags": [
                {
                    "marker": "1",
                    "category": "retention",
                    "summary": "One-time retention grant",
                    "verbatim_quote": (
                        "Includes a one-time retention grant of $2,000,000 "
                        "in restricted stock units"
                    ),
                },
                {
                    "marker": "2",
                    "category": "severance",
                    "summary": "Cash severance",
                    "verbatim_quote": (
                        "Includes $1,200,000 in cash severance payable upon separation"
                    ),
                },
            ]
        }
    )

    call_idx = 0

    def openai_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal call_idx
        content = sct_json if call_idx == 0 else fn_json
        call_idx += 1
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"total_tokens": 250},
            },
        )

    gemini = GeminiClient(
        api_key="test-gemini-key",
        http_client=httpx.Client(transport=httpx.MockTransport(gemini_429)),
    )
    openai = OpenAIClient(
        api_key="test-openai-key",
        http_client=httpx.Client(transport=httpx.MockTransport(openai_handler)),
    )
    orchestrator = FailoverOrchestrator(
        primary=gemini,
        fallback=openai,
        max_retries=1,
        backoff_base_sec=0.0,
    )

    sct_payload: ExtractedSctPayload
    fn_payload: ExtractedFootnotesPayload
    sct_payload, fn_payload, audit = extract_sct_and_footnotes(table, orchestrator)

    assert audit["fallback_used"] is True
    assert audit["provider"] == "openai"
    assert len(sct_payload.rows) == 1

    raw = sct_payload.rows[0]
    row = CompensationRow(
        executive_name=raw.executive_name,
        title=raw.title,
        is_ceo=raw.is_ceo,
        is_partial_year=is_partial_year_role(raw.title),
        fiscal_year=raw.fiscal_year,
        currency=table.currency,
        unit_multiplier=table.unit_multiplier,
        salary=parse_money_cell(raw.salary_raw),
        bonus=parse_money_cell(raw.bonus_raw),
        stock_awards=parse_money_cell(raw.stock_awards_raw),
        option_awards=(
            parse_money_cell(raw.option_awards_raw) if raw.option_awards_raw is not None else None
        ),
        non_equity_incentive=parse_money_cell(raw.non_equity_incentive_raw),
        pension_nqdc=(
            parse_money_cell(raw.pension_nqdc_raw) if raw.pension_nqdc_raw is not None else None
        ),
        all_other_comp=parse_money_cell(raw.all_other_comp_raw),
        reported_total=parse_money_cell(raw.reported_total_raw),
        footnotes=fn_payload.flags,
    )

    verified = verify_compensation_row(row)
    granted = compute_granted_pay(verified)

    assert verified.status is VerificationStatus.NEEDS_REVIEW
    assert "footnote_anomaly:1" in verified.flag_reasons
    assert "footnote_anomaly:2" in verified.flag_reasons
    assert verified.recomputed_total == Decimal("6900000")
    assert granted == Decimal("5650000")

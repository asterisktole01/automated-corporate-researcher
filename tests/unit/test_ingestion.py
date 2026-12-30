"""Unit tests for SEC EDGAR ingestion (zero live network calls)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from corp_researcher.ingestion import (
    EdgarClient,
    EdgarError,
    FilingCache,
    RateLimiter,
    normalize_cik,
    parse_company_tickers,
    select_latest_proxy_filing,
)


def test_normalize_cik_pads_and_validates() -> None:
    assert normalize_cik(320193) == "0000320193"
    assert normalize_cik("000320193") == "0000320193"
    with pytest.raises(EdgarError):
        normalize_cik("abc")


def test_rate_limiter_enforces_minimum_interval() -> None:
    now = 0.0
    slept: list[float] = []

    def fake_clock() -> float:
        return now

    def fake_sleep(seconds: float) -> None:
        nonlocal now
        slept.append(seconds)
        now += seconds

    limiter = RateLimiter(max_rps=5, clock=fake_clock, sleeper=fake_sleep)
    limiter.acquire()
    limiter.acquire()

    assert len(slept) == 1
    assert slept[0] == pytest.approx(0.2, abs=1e-6)


def test_select_latest_proxy_prefers_amendment_on_same_date() -> None:
    submissions = {
        "cik": "320193",
        "name": "Example Corp",
        "filings": {
            "recent": {
                "form": ["10-K", "DEF 14A", "DEF 14A/A"],
                "filingDate": ["2025-11-01", "2026-03-10", "2026-03-10"],
                "accessionNumber": [
                    "0000320193-25-000001",
                    "0000320193-26-000010",
                    "0000320193-26-000011",
                ],
                "primaryDocument": ["k.htm", "def14a.htm", "def14aa.htm"],
            }
        },
    }

    meta = select_latest_proxy_filing(submissions, ticker="EXMP", proxy_year=2026)
    assert meta.form_type == "DEF 14A/A"
    assert meta.filing_date == date(2026, 3, 10)
    assert meta.accession_number == "0000320193-26-000011"
    assert meta.edgar_url.endswith("/def14aa.htm")


def test_edgar_client_validates_user_agent() -> None:
    with pytest.raises(ValueError, match="User-Agent"):
        EdgarClient(user_agent="NoEmailHere")


def test_edgar_client_uses_cache_on_repeat_fetch(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "company_tickers.json" in str(request.url):
            return httpx.Response(
                200,
                json={"0": {"cik_str": 12345, "ticker": "ACME", "title": "Acme Inc."}},
            )
        if "submissions/CIK0000012345.json" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "cik": "0000012345",
                    "name": "Acme Inc.",
                    "filings": {
                        "recent": {
                            "form": ["DEF 14A"],
                            "filingDate": ["2026-04-01"],
                            "accessionNumber": ["0000012345-26-000009"],
                            "primaryDocument": ["proxy.htm"],
                        }
                    },
                },
            )
        return httpx.Response(200, text="<html><body>Proxy Filing</body></html>")

    mock_http = httpx.Client(transport=httpx.MockTransport(handler))
    client = EdgarClient(
        user_agent="AICorporateResearcher test@example.com",
        cache_dir=tmp_path,
        http_client=mock_http,
    )

    meta = client.get_latest_proxy_metadata("acme")
    html_first = client.fetch_filing_html(meta)
    html_second = client.fetch_filing_html(meta)

    assert html_first == html_second
    assert len(calls) == 3  # tickers + submissions + filing (second fetch hit cache)
    assert FilingCache(tmp_path).get(meta.cik, meta.accession_number) is not None


def test_parse_company_tickers_ignores_malformed_entries() -> None:
    raw = json.loads('{"0": {"cik_str": 42, "ticker": "foo", "title": "Foo"}, "1": "bad"}')
    mapping = parse_company_tickers(raw)
    assert mapping == {"FOO": ("0000000042", "Foo")}

"""SEC EDGAR client, ticker-to-CIK resolver, rate limiter, and disk cache.

All HTTP interactions accept an injectable ``httpx.Client`` so unit tests
can run deterministically using ``httpx.MockTransport`` with zero live calls.
"""

from __future__ import annotations

import contextlib
import json
import re
import threading
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import structlog

from corp_researcher.schemas import FilingMetadata

logger = structlog.get_logger(__name__)

SEC_COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS_URL_TMPL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_ARCHIVE_URL_TMPL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_no_nodash}/{doc}"

PROXY_FORMS = frozenset({"DEF 14A", "DEF 14A/A"})


class EdgarError(Exception):
    """Raised when SEC EDGAR ingestion or resolution fails."""


class RateLimiter:
    """Thread-safe minimum-interval rate limiter complying with SEC Fair Access."""

    def __init__(
        self,
        max_rps: int = 8,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if not 1 <= max_rps <= 10:
            raise ValueError(f"max_rps must be between 1 and 10, got {max_rps}")
        self._min_interval = 1.0 / float(max_rps)
        self._clock = clock
        self._sleeper = sleeper
        self._lock = threading.Lock()
        self._last_request_at: float | None = None

    def acquire(self) -> None:
        """Block until the next request is allowed under the rate limit."""
        with self._lock:
            now = self._clock()
            if self._last_request_at is not None:
                elapsed = now - self._last_request_at
                wait_for = self._min_interval - elapsed
                if wait_for > 0:
                    self._sleeper(wait_for)
                    now = self._clock()
            self._last_request_at = now


class FilingCache:
    """Local disk cache for raw DEF 14A HTML filings keyed by (cik, accession_number)."""

    def __init__(self, cache_dir: Path) -> None:
        self._cache_dir = cache_dir

    def _path_for(self, cik: str, accession_number: str) -> Path:
        safe_cik = cik.zfill(10)
        safe_acc = accession_number.replace("/", "_")
        return self._cache_dir / f"{safe_cik}_{safe_acc}.html"

    def get(self, cik: str, accession_number: str) -> str | None:
        path = self._path_for(cik, accession_number)
        if not path.exists():
            return None
        return path.read_text(encoding="utf-8")

    def put(self, cik: str, accession_number: str, html: str) -> Path:
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        path = self._path_for(cik, accession_number)
        path.write_text(html, encoding="utf-8")
        return path


def normalize_cik(cik: str | int) -> str:
    """Zero-pad a CIK to SEC's canonical 10-digit string format."""
    digits = "".join(ch for ch in str(cik) if ch.isdigit())
    if not digits:
        raise EdgarError(f"Invalid CIK value: {cik!r}")
    return digits.zfill(10)


def parse_company_tickers(payload: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Map uppercase ticker -> (10-digit CIK, company title) from SEC JSON."""
    mapping: dict[str, tuple[str, str]] = {}
    for entry in payload.values():
        if not isinstance(entry, dict):
            continue
        raw_ticker = entry.get("ticker")
        raw_cik = entry.get("cik_str")
        raw_title = entry.get("title", "")
        if raw_ticker is None or raw_cik is None:
            continue
        ticker = str(raw_ticker).strip().upper()
        mapping[ticker] = (normalize_cik(raw_cik), str(raw_title).strip())
    return mapping


def select_latest_proxy_filing(
    submissions: dict[str, Any],
    *,
    ticker: str,
    proxy_year: int | None = None,
) -> FilingMetadata:
    """Select the latest DEF 14A or DEF 14A/A filing from a submissions payload.

    When both a ``DEF 14A`` and a ``DEF 14A/A`` exist for the same proxy year
    (matched by ``filingDate`` year), the ``DEF 14A/A`` amendment is preferred
    if its filing date is on or after the original filing.
    """
    cik = normalize_cik(submissions.get("cik", ""))
    company_name = str(submissions.get("name", ticker)).strip()
    recent = submissions.get("filings", {}).get("recent", {})

    forms: list[str] = recent.get("form", [])
    filing_dates: list[str] = recent.get("filingDate", [])
    accessions: list[str] = recent.get("accessionNumber", [])
    primary_docs: list[str] = recent.get("primaryDocument", [])

    candidates: list[tuple[date, int, str, str, str]] = []
    for form, fdate_str, acc, doc in zip(
        forms, filing_dates, accessions, primary_docs, strict=False
    ):
        norm_form = str(form).strip().upper()
        if norm_form not in PROXY_FORMS:
            continue
        fdate = date.fromisoformat(str(fdate_str))
        if proxy_year is not None and fdate.year != proxy_year:
            continue
        # Rank amendments (1) slightly above originals (0) on the same filing date.
        amendment_rank = 1 if norm_form == "DEF 14A/A" else 0
        candidates.append((fdate, amendment_rank, norm_form, str(acc), str(doc)))

    if not candidates:
        year_msg = f" for year {proxy_year}" if proxy_year is not None else ""
        raise EdgarError(f"No DEF 14A / DEF 14A/A filing found for {ticker} ({cik}){year_msg}")

    # Pick latest filing date; break ties in favor of DEF 14A/A.
    best_date, _, best_form, best_acc, best_doc = max(
        candidates, key=lambda item: (item[0], item[1])
    )
    edgar_url = SEC_ARCHIVE_URL_TMPL.format(
        cik_int=int(cik),
        acc_no_nodash=best_acc.replace("-", ""),
        doc=best_doc,
    )
    return FilingMetadata(
        ticker=ticker.upper(),
        cik=cik,
        company_name=company_name,
        form_type=best_form,
        accession_number=best_acc,
        filing_date=best_date,
        edgar_url=edgar_url,
    )


class EdgarClient:
    """Rate-limited, cache-aware SEC EDGAR HTTP client."""

    def __init__(
        self,
        user_agent: str,
        *,
        rate_limit_rps: int = 8,
        cache_dir: Path | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        cleaned_ua = user_agent.strip()
        if not cleaned_ua or "@" not in cleaned_ua:
            raise ValueError(
                "SEC EDGAR requires a User-Agent containing an app name and contact email "
                "(e.g., 'AICorporateResearcher dev@example.com')."
            )
        self._user_agent = cleaned_ua
        self._limiter = RateLimiter(max_rps=rate_limit_rps)
        self._cache = FilingCache(cache_dir or Path("data/raw"))
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            headers={"User-Agent": self._user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=30.0,
            follow_redirects=True,
        )

    def close(self) -> None:
        """Close the underlying HTTP client if owned by this instance."""
        if self._owns_client:
            self._client.close()

    def _get(self, url: str) -> httpx.Response:
        self._limiter.acquire()
        response = self._client.get(url, headers={"User-Agent": self._user_agent})
        response.raise_for_status()
        return response

    def resolve_ticker(self, ticker: str) -> tuple[str, str]:
        """Resolve a stock ticker symbol to (10-digit CIK, company name)."""
        normalized = ticker.strip().upper()
        payload = self._get(SEC_COMPANY_TICKERS_URL).json()
        mapping = parse_company_tickers(payload)
        if normalized not in mapping:
            raise EdgarError(
                f"We couldn't find the ticker '{normalized}'. "
                "Please double-check the symbol (for example: AAPL, MSFT, TSLA, or JPM)."
            )
        return mapping[normalized]

    def get_latest_proxy_metadata(
        self,
        ticker: str,
        *,
        proxy_year: int | None = None,
    ) -> FilingMetadata:
        """Fetch submissions JSON and select the latest DEF 14A / DEF 14A/A filing."""
        cik, _ = self.resolve_ticker(ticker)
        url = SEC_SUBMISSIONS_URL_TMPL.format(cik=cik)
        submissions = self._get(url).json()
        return select_latest_proxy_filing(submissions, ticker=ticker, proxy_year=proxy_year)

    def fetch_filing_html(self, metadata: FilingMetadata, *, use_cache: bool = True) -> str:
        """Return raw filing HTML, serving from disk cache when available."""
        if use_cache:
            cached = self._cache.get(metadata.cik, metadata.accession_number)
            if cached is not None:
                logger.info(
                    "edgar_cache_hit",
                    ticker=metadata.ticker,
                    cik=metadata.cik,
                    accession_number=metadata.accession_number,
                )
                return cached

        html = self._get(metadata.edgar_url).text
        self._cache.put(metadata.cik, metadata.accession_number, html)
        logger.info(
            "edgar_filing_fetched",
            ticker=metadata.ticker,
            cik=metadata.cik,
            accession_number=metadata.accession_number,
            bytes=len(html),
        )
        return html


_EDGAR_URL_RE = re.compile(
    r"^/Archives/edgar/data/(\d+)/(\d{18})/([^/]+)$",
    re.IGNORECASE,
)
_FILENAME_DATE_RE = re.compile(r"(\d{4})(\d{2})(\d{2})")
_ALLOWED_SEC_HOSTS = frozenset({"www.sec.gov", "sec.gov"})


def parse_edgar_filing_url(url: str, *, ticker: str = "") -> FilingMetadata:
    """Validate and parse a direct SEC EDGAR filing URL into ``FilingMetadata``.

    Supports both direct archive links and SEC Inline XBRL viewer links
    (``https://www.sec.gov/ix?doc=/Archives/edgar/data/...``). Restricts URLs
    to ``sec.gov`` archive paths to prevent arbitrary SSRF fetches.
    """
    cleaned = url.strip()
    if not cleaned:
        raise EdgarError("SEC EDGAR filing URL cannot be empty.")
    parsed = urlparse(cleaned)
    if parsed.scheme == "http" and parsed.netloc.lower() in _ALLOWED_SEC_HOSTS:
        raise EdgarError("Please use https:// instead of http:// for SEC EDGAR URLs.")
    if parsed.scheme != "https" or parsed.netloc.lower() not in _ALLOWED_SEC_HOSTS:
        raise EdgarError(
            "Invalid URL. Please paste a valid SEC EDGAR filing link starting with "
            "https://www.sec.gov/Archives/edgar/data/... (or an sec.gov/ix?doc=... viewer link)."
        )

    archive_path = parsed.path
    # Unwrap SEC Inline XBRL Viewer URLs like /ix?doc=/Archives/edgar/data/...
    if archive_path.lower().rstrip("/") in {"/ix", "/ixviewer"}:
        doc_values = parse_qs(parsed.query).get("doc")
        if doc_values and doc_values[0].startswith("/Archives/"):
            archive_path = doc_values[0]

    match = _EDGAR_URL_RE.match(archive_path)
    if not match:
        raise EdgarError(
            "Invalid URL format. Please paste a direct DEF 14A filing link from sec.gov, "
            "for example: https://www.sec.gov/Archives/edgar/data/1318605/"
            "000156459022024064/tsla-def14a_20220804.htm"
        )

    raw_cik, raw_acc, filename = match.groups()
    cik = normalize_cik(raw_cik)
    accession_number = f"{raw_acc[:10]}-{raw_acc[10:12]}-{raw_acc[12:]}"
    canonical_url = f"https://www.sec.gov{archive_path}"

    inferred_date = date.today()
    date_match = _FILENAME_DATE_RE.search(filename)
    if date_match:
        with contextlib.suppress(ValueError):
            inferred_date = date(
                int(date_match.group(1)),
                int(date_match.group(2)),
                int(date_match.group(3)),
            )

    inferred_ticker = ticker.strip().upper()
    if not inferred_ticker:
        prefix = filename.split("-")[0].split("_")[0].strip().upper()
        inferred_ticker = prefix if prefix.isalpha() and len(prefix) <= 6 else f"CIK{int(cik)}"

    return FilingMetadata(
        ticker=inferred_ticker,
        cik=cik,
        company_name=f"{inferred_ticker} ({filename})",
        form_type="DEF 14A",
        accession_number=accession_number,
        filing_date=inferred_date,
        edgar_url=canonical_url,
    )


def save_ticker_cache(path: Path, payload: dict[str, Any]) -> None:
    """Persist company_tickers.json locally for offline/repeated lookups."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")

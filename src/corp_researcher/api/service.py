"""Application service orchestrating ingestion, parsing, LLM extraction, verification, and cache."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from corp_researcher.config import Settings
from corp_researcher.extraction import (
    FailoverOrchestrator,
    GeminiClient,
    LLMClient,
    OpenAIClient,
    extract_sct_and_footnotes,
)
from corp_researcher.finance import compute_granted_pay
from corp_researcher.ingestion import EdgarClient, parse_edgar_filing_url
from corp_researcher.parsing import (
    extract_pvp_ixbrl_anchors,
    is_partial_year_role,
    parse_money_cell,
    select_best_sct_table,
)
from corp_researcher.schemas import (
    AuditMetadata,
    CompensationRow,
    FilingMetadata,
)
from corp_researcher.storage import Repository, StoredRun
from corp_researcher.verification import verify_compensation_row


class AnalysisService:
    """High-level pipeline facade injected into FastAPI routes."""

    def __init__(
        self,
        *,
        settings: Settings,
        repository: Repository,
        orchestrator: FailoverOrchestrator | None = None,
        edgar_client: EdgarClient | None = None,
    ) -> None:
        self._settings = settings
        self._repo = repository
        self._orchestrator = orchestrator
        self._edgar_client = edgar_client

    def _get_orchestrator(self) -> FailoverOrchestrator:
        if self._orchestrator is not None:
            return self._orchestrator
        if not self._settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY must be configured to run live analyses.")
        primary: LLMClient = GeminiClient(
            self._settings.gemini_api_key,
            model=self._settings.gemini_model,
        )
        fallback: LLMClient | None = (
            OpenAIClient(self._settings.openai_api_key, model=self._settings.openai_model)
            if self._settings.openai_api_key
            else None
        )
        return FailoverOrchestrator(primary=primary, fallback=fallback)

    def _get_edgar_client(self) -> EdgarClient:
        if self._edgar_client is not None:
            return self._edgar_client
        return EdgarClient(
            user_agent=self._settings.sec_user_agent,
            rate_limit_rps=self._settings.sec_rate_limit_rps,
        )

    def analyze_html(
        self,
        *,
        html: str,
        filing: FilingMetadata,
        prompt_version: str = "v1",
        force_refresh: bool = False,
    ) -> StoredRun:
        """Run cache-first extraction, verification, and persistence for a filing HTML string."""
        if not force_refresh:
            cached = self._repo.get_cached_run(
                cik=filing.cik,
                accession_number=filing.accession_number,
                prompt_version=prompt_version,
            )
            if cached is not None:
                return cached

        table = select_best_sct_table(html)
        anchors = extract_pvp_ixbrl_anchors(html)
        orchestrator = self._get_orchestrator()
        sct_payload, fn_payload, audit_info = extract_sct_and_footnotes(
            table,
            orchestrator,
            prompt_version=prompt_version,
        )

        rows: list[CompensationRow] = []
        ixbrl_reconciled: bool | None = None
        for raw in sct_payload.rows:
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
                    parse_money_cell(raw.option_awards_raw)
                    if raw.option_awards_raw is not None
                    else None
                ),
                non_equity_incentive=parse_money_cell(raw.non_equity_incentive_raw),
                pension_nqdc=(
                    parse_money_cell(raw.pension_nqdc_raw)
                    if raw.pension_nqdc_raw is not None
                    else None
                ),
                all_other_comp=parse_money_cell(raw.all_other_comp_raw),
                reported_total=parse_money_cell(raw.reported_total_raw),
                footnotes=fn_payload.flags,
            )
            verified = verify_compensation_row(row, ixbrl_peo_total=anchors.peo_sct_total)
            if verified.is_ceo and anchors.peo_sct_total is not None and ixbrl_reconciled is None:
                ixbrl_reconciled = not any(
                    "ixbrl_peo_mismatch" in reason for reason in verified.flag_reasons
                )
            granted = compute_granted_pay(verified)
            rows.append(verified.model_copy(update={"granted_pay": granted}))

        audit = AuditMetadata(
            run_id=f"run-{uuid.uuid4().hex[:12]}",
            created_at=datetime.now(UTC),
            provider=str(audit_info["provider"]),
            model_used=str(audit_info["model_used"]),
            prompt_version=str(audit_info["prompt_version"]),
            fallback_used=bool(audit_info["fallback_used"]),
            fallback_reason=(
                str(audit_info["fallback_reason"])
                if audit_info.get("fallback_reason") is not None
                else None
            ),
            ixbrl_peo_total=anchors.peo_sct_total,
            ixbrl_reconciled=ixbrl_reconciled,
            latency_ms=int(str(audit_info["latency_ms"])),
            total_tokens=int(str(audit_info["total_tokens"])),
        )
        return self._repo.save_run(filing=filing, rows=rows, audit=audit)

    def analyze_ticker(
        self,
        *,
        ticker: str,
        proxy_year: int | None = None,
        prompt_version: str = "v1",
        force_refresh: bool = False,
    ) -> StoredRun:
        """Fetch latest DEF 14A / DEF 14A/A from SEC EDGAR and analyze it."""
        edgar = self._get_edgar_client()
        filing = edgar.get_latest_proxy_metadata(ticker, proxy_year=proxy_year)
        if not force_refresh:
            cached = self._repo.get_cached_run(
                cik=filing.cik,
                accession_number=filing.accession_number,
                prompt_version=prompt_version,
            )
            if cached is not None:
                return cached
        html = edgar.fetch_filing_html(filing)
        return self.analyze_html(
            html=html,
            filing=filing,
            prompt_version=prompt_version,
            force_refresh=force_refresh,
        )

    def analyze_url(
        self,
        *,
        url: str,
        ticker: str = "",
        prompt_version: str = "v1",
        force_refresh: bool = False,
    ) -> StoredRun:
        """Fetch a direct public SEC EDGAR DEF 14A URL and analyze it."""
        filing = parse_edgar_filing_url(url, ticker=ticker)
        if not force_refresh:
            cached = self._repo.get_cached_run(
                cik=filing.cik,
                accession_number=filing.accession_number,
                prompt_version=prompt_version,
            )
            if cached is not None:
                return cached
        edgar = self._get_edgar_client()
        html = edgar.fetch_filing_html(filing, use_cache=not force_refresh)
        return self.analyze_html(
            html=html,
            filing=filing,
            prompt_version=prompt_version,
            force_refresh=force_refresh,
        )

    @staticmethod
    def build_uploaded_filing_metadata(
        *,
        filename: str,
        html_bytes: bytes,
        ticker: str = "UPLOAD",
    ) -> FilingMetadata:
        """Create deterministic ``FilingMetadata`` for a user-uploaded public HTML file."""
        digest = hashlib.sha256(html_bytes).hexdigest()[:12]
        return FilingMetadata(
            ticker=ticker.strip().upper() or "UPLOAD",
            cik="0000000000",
            company_name=filename,
            form_type="DEF 14A (upload)",
            accession_number=f"upload-{digest}",
            filing_date=date.today(),
            edgar_url=f"upload://{filename}",
        )


def serialize_run(run: StoredRun) -> dict[str, object]:
    """Convert a ``StoredRun`` into a JSON-serializable API dictionary."""
    return {
        "filing": run.filing.model_dump(mode="json"),
        "audit": run.audit.model_dump(mode="json"),
        "rows": [
            {
                **r.model_dump(mode="json"),
                "recomputed_total": str(r.recomputed_total or Decimal("0")),
            }
            for r in run.rows
        ],
    }

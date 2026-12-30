"""Offline & live LLM evaluation harness for DEF 14A extraction.

Usage:
    uv run python -m evals.run            # Runs offline deterministic mock baseline
    uv run python -m evals.run --live     # Runs against configured Gemini/OpenAI keys
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from corp_researcher.config import get_settings
from corp_researcher.extraction import (
    ExtractedSctPayload,
    FailoverOrchestrator,
    GeminiClient,
    LLMClient,
    LLMResult,
    OpenAIClient,
    TModel,
    extract_sct_and_footnotes,
)
from corp_researcher.parsing import parse_money_cell, select_best_sct_table

ROOT_DIR = Path(__file__).resolve().parent.parent
DATASET_PATH = ROOT_DIR / "evals" / "dataset" / "baseline.json"
REPORTS_DIR = ROOT_DIR / "evals" / "reports"
FIXTURES_DIR = ROOT_DIR / "tests" / "fixtures"

NUMERIC_FIELDS = (
    "salary",
    "bonus",
    "stock_awards",
    "non_equity_incentive",
    "all_other_comp",
    "reported_total",
)


@dataclass
class EvalMetrics:
    total_cases: int
    schema_valid_cases: int
    numeric_fields_total: int
    numeric_fields_exact: int
    expected_flags_total: int
    expected_flags_recalled: int
    citations_total: int
    citations_grounded: int
    total_latency_ms: int
    total_tokens: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_cases": self.total_cases,
            "schema_validity_rate": round(self.schema_valid_cases / max(1, self.total_cases), 4),
            "numeric_exact_match_rate": round(
                self.numeric_fields_exact / max(1, self.numeric_fields_total), 4
            ),
            "footnote_flag_recall": round(
                self.expected_flags_recalled / max(1, self.expected_flags_total), 4
            ),
            "citation_grounding_rate": round(
                self.citations_grounded / max(1, self.citations_total), 4
            ),
            "total_latency_ms": self.total_latency_ms,
            "total_tokens": self.total_tokens,
        }


class _OfflineMockClient:
    """Deterministic mock LLM client for CI/offline eval harness verification."""

    provider_name = "offline-mock"
    model_name = "mock-v1"

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[TModel],
    ) -> LLMResult[TModel]:
        if response_schema is ExtractedSctPayload:
            payload = json.loads(user_prompt)
            rows_out = []
            for r in payload["rows"]:
                # Map standard fixture shapes deterministically
                if len(r) == 9:
                    rows_out.append(
                        {
                            "executive_name": r[0].split(",")[0].strip(),
                            "title": r[0].split(",")[1].strip() if "," in r[0] else "NEO",
                            "is_ceo": "ceo" in r[0].lower() or "chief executive" in r[0].lower(),
                            "fiscal_year": int(r[1]),
                            "salary_raw": r[2],
                            "bonus_raw": r[3],
                            "stock_awards_raw": r[4],
                            "option_awards_raw": r[5],
                            "non_equity_incentive_raw": r[6],
                            "all_other_comp_raw": r[7],
                            "reported_total_raw": r[8],
                        }
                    )
                else:
                    rows_out.append(
                        {
                            "executive_name": r[0].split(",")[0].strip(),
                            "title": r[0].split(",")[1].strip() if "," in r[0] else "NEO",
                            "is_ceo": "ceo" in r[0].lower() or "chief executive" in r[0].lower(),
                            "fiscal_year": int(r[1]),
                            "salary_raw": r[2],
                            "bonus_raw": r[3],
                            "stock_awards_raw": r[4],
                            "all_other_comp_raw": r[5],
                            "reported_total_raw": r[6],
                        }
                    )
            data = response_schema.model_validate({"rows": rows_out})
        else:
            footnotes: dict[str, str] = json.loads(user_prompt)
            flags = []
            for marker, text in footnotes.items():
                lower = text.lower()
                for cat in ("retention", "severance", "sign-on"):
                    if cat in lower:
                        flags.append(
                            {
                                "marker": marker,
                                "category": cat,
                                "summary": f"Detected {cat}",
                                "verbatim_quote": text,
                            }
                        )
            data = response_schema.model_validate({"flags": flags})

        return LLMResult(
            data=data,
            provider=self.provider_name,
            model_used=self.model_name,
            latency_ms=1,
            total_tokens=0,
        )


def _build_orchestrator(live: bool) -> FailoverOrchestrator:
    if not live:
        return FailoverOrchestrator(primary=_OfflineMockClient())
    settings = get_settings()
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY must be set in .env for --live evals.")
    primary: LLMClient = GeminiClient(settings.gemini_api_key, model=settings.gemini_model)
    fallback: LLMClient | None = (
        OpenAIClient(settings.openai_api_key, model=settings.openai_model)
        if settings.openai_api_key
        else None
    )
    return FailoverOrchestrator(primary=primary, fallback=fallback)


def run_eval(*, live: bool = False) -> dict[str, Any]:
    """Execute evaluation over ``evals/dataset/baseline.json`` and save report."""
    cases: list[dict[str, Any]] = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    orchestrator = _build_orchestrator(live=live)

    metrics = EvalMetrics(
        total_cases=len(cases),
        schema_valid_cases=0,
        numeric_fields_total=0,
        numeric_fields_exact=0,
        expected_flags_total=0,
        expected_flags_recalled=0,
        citations_total=0,
        citations_grounded=0,
        total_latency_ms=0,
        total_tokens=0,
    )

    for case in cases:
        html = (FIXTURES_DIR / case["fixture_file"]).read_text(encoding="utf-8")
        table = select_best_sct_table(html)
        sct_payload, fn_payload, audit = extract_sct_and_footnotes(table, orchestrator)

        metrics.schema_valid_cases += 1
        metrics.total_latency_ms += int(audit["latency_ms"])  # type: ignore[arg-type]
        metrics.total_tokens += int(audit["total_tokens"])  # type: ignore[arg-type]

        for exp_row, got_row in zip(case["expected_rows"], sct_payload.rows, strict=False):
            for field in NUMERIC_FIELDS:
                metrics.numeric_fields_total += 1
                got_val = parse_money_cell(getattr(got_row, f"{field}_raw"))
                if got_val == Decimal(exp_row[field]):
                    metrics.numeric_fields_exact += 1

        got_cats = {f.category.lower() for f in fn_payload.flags}
        for exp_cat in case["expected_flag_categories"]:
            metrics.expected_flags_total += 1
            if exp_cat.lower() in got_cats:
                metrics.expected_flags_recalled += 1

        footnote_blob = " ".join(table.footnotes.values()).lower()
        for flag in fn_payload.flags:
            metrics.citations_total += 1
            if flag.verbatim_quote.lower() in footnote_blob:
                metrics.citations_grounded += 1

    report = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "mode": "live" if live else "offline-mock",
        "metrics": metrics.to_dict(),
    }
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = REPORTS_DIR / "latest_eval.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run AI Corporate Researcher evals.")
    parser.add_argument("--live", action="store_true", help="Call live Gemini/OpenAI APIs.")
    args = parser.parse_args()
    report = run_eval(live=args.live)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

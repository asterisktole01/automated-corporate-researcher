"""Offline FastAPI integration tests using TestClient, in-memory SQLite, and mock LLM."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from corp_researcher.api.app import create_app
from corp_researcher.api.service import AnalysisService
from corp_researcher.config import Settings
from corp_researcher.extraction import (
    ExtractedFootnotesPayload,
    ExtractedSctPayload,
    ExtractedSctRow,
    FailoverOrchestrator,
    LLMResult,
    TModel,
)
from corp_researcher.storage import Repository

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


class _FakeLLM:
    provider_name = "fake-gemini"
    model_name = "fake-v1"

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[TModel],
    ) -> LLMResult[TModel]:
        if response_schema is ExtractedSctPayload:
            data = ExtractedSctPayload(
                rows=[
                    ExtractedSctRow(
                        executive_name="Sofia Alvarez",
                        title="CEO",
                        is_ceo=True,
                        fiscal_year=2025,
                        salary_raw="$420,000",
                        bonus_raw="$50,000",
                        stock_awards_raw="$300,000",
                        all_other_comp_raw="$15,000",
                        reported_total_raw="$785,000",
                    )
                ]
            )
            return LLMResult(
                data=data,  # type: ignore[arg-type]
                provider=self.provider_name,
                model_used=self.model_name,
                latency_ms=10,
                total_tokens=100,
            )
        return LLMResult(
            data=ExtractedFootnotesPayload(flags=[]),  # type: ignore[arg-type]
            provider=self.provider_name,
            model_used=self.model_name,
            latency_ms=5,
            total_tokens=20,
        )


def _build_test_client(*, access_key: str | None = None) -> TestClient:
    settings = Settings(database_url="sqlite:///:memory:", app_access_key=access_key)
    repo = Repository(settings.database_url)
    repo.init_db()
    orchestrator = FailoverOrchestrator(primary=_FakeLLM())
    svc = AnalysisService(settings=settings, repository=repo, orchestrator=orchestrator)
    app = create_app(settings=settings, repository=repo, service=svc)
    return TestClient(app)


def test_health_endpoint() -> None:
    client = _build_test_client()
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert resp.json()["db_backend"] == "sqlite"


def test_unreachable_postgres_falls_back_to_sqlite_without_crashing(
    tmp_path: Path, monkeypatch: object
) -> None:
    import pytest

    assert isinstance(monkeypatch, pytest.MonkeyPatch)
    monkeypatch.chdir(tmp_path)
    bad_settings = Settings(
        database_url="postgresql://postgres:badpass@127.0.0.1:1/postgres",
    )
    app = create_app(settings=bad_settings)
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["db_backend"] == "sqlite"
    assert "db_warning" in resp.json()


def test_upload_analyze_list_and_export_excel() -> None:
    client = _build_test_client()
    html_bytes = (FIXTURES_DIR / "07_src_two_year.html").read_bytes()

    resp = client.post(
        "/api/v1/analyze/upload",
        data={"ticker": "SRC"},
        files={"file": ("07_src_two_year.html", html_bytes, "text/html")},
    )
    assert resp.status_code == 200
    body = resp.json()
    run_id = body["audit"]["run_id"]
    assert body["filing"]["ticker"] == "SRC"
    assert body["rows"][0]["status"] == "VERIFIED"

    # Cached run appears in list
    runs_resp = client.get("/api/v1/runs")
    assert runs_resp.status_code == 200
    assert any(r["run_id"] == run_id for r in runs_resp.json())

    # Excel export returns valid 4-tab .xlsx
    export_resp = client.get(f"/api/v1/runs/{run_id}/export.xlsx")
    assert export_resp.status_code == 200
    assert "spreadsheetml.sheet" in export_resp.headers["content-type"]
    wb = load_workbook(BytesIO(export_resp.content), data_only=False)
    assert wb.sheetnames == ["Summary_Comp", "Granted_Pay", "Flags_&_Review", "Audit_Trail"]


def test_access_key_gate_blocks_unauthorized_requests() -> None:
    client = _build_test_client(access_key="secret-123")
    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/runs").status_code == 401
    assert client.get("/api/v1/runs", headers={"X-API-Key": "secret-123"}).status_code == 200


def test_analyze_url_rejects_non_sec_domain() -> None:
    client = _build_test_client()
    resp = client.post(
        "/api/v1/analyze/url",
        json={"url": "https://evil.example.com/Archives/edgar/data/1/000000000000000001/a.htm"},
    )
    assert resp.status_code == 400
    assert "sec.gov" in resp.json()["detail"]


def test_empty_ticker_and_empty_upload_return_400() -> None:
    client = _build_test_client()
    assert client.post("/api/v1/analyze", json={"ticker": "   "}).status_code == 400
    assert client.post("/api/v1/analyze/url", json={"url": "   "}).status_code == 400
    empty_resp = client.post(
        "/api/v1/analyze/upload",
        data={"ticker": "EMPTY"},
        files={"file": ("empty.html", b"   ", "text/html")},
    )
    assert empty_resp.status_code == 400
    assert "empty" in empty_resp.json()["detail"].lower()

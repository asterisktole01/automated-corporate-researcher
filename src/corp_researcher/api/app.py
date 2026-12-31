"""FastAPI REST API for AI Corporate Researcher."""

from __future__ import annotations

import httpx
import structlog
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from corp_researcher.api.service import AnalysisService, serialize_run
from corp_researcher.config import Settings, get_settings
from corp_researcher.export import build_compensation_workbook
from corp_researcher.extraction import LLMProviderError
from corp_researcher.ingestion import EdgarError
from corp_researcher.parsing import ParsingError
from corp_researcher.storage import Repository

logger = structlog.get_logger(__name__)
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class AnalyzeTickerRequest(BaseModel):
    """Request body for ticker-based DEF 14A analysis."""

    ticker: str
    proxy_year: int | None = None
    prompt_version: str = "v1"
    force_refresh: bool = False


class AnalyzeUrlRequest(BaseModel):
    """Request body for direct SEC EDGAR filing URL analysis."""

    url: str
    ticker: str = ""
    prompt_version: str = "v1"
    force_refresh: bool = False


def create_app(
    *,
    settings: Settings | None = None,
    repository: Repository | None = None,
    service: AnalysisService | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings or get_settings()
    db_warning: str | None = None
    if repository is not None:
        repo = repository
        repo.init_db()
    else:
        try:
            repo = Repository(cfg.database_url)
            repo.init_db()
        except Exception as exc:
            logger.warning(
                "database_init_failed_falling_back_to_sqlite",
                error=str(exc),
            )
            db_warning = (
                "Primary DATABASE_URL unreachable; using local SQLite fallback. "
                "For Supabase on Render Free, use the IPv4 Session Pooler URL "
                "(*.pooler.supabase.com)."
            )
            repo = Repository("sqlite:///./data/researcher.db")
            repo.init_db()
    svc = service or AnalysisService(settings=cfg, repository=repo)

    app = FastAPI(
        title="AI Corporate Researcher API",
        version="0.1.0",
        description="Automated SEC DEF 14A executive compensation extraction & verification.",
    )

    def require_access_key(x_api_key: str | None = Header(default=None)) -> None:
        if cfg.app_access_key and x_api_key != cfg.app_access_key:
            raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key header.")

    @app.get("/health")
    def health() -> dict[str, str]:
        payload: dict[str, str] = {"status": "ok", "db_backend": repo.backend_name}
        if db_warning:
            payload["db_warning"] = db_warning
        return payload

    def _map_upstream_http_error(exc: httpx.HTTPError) -> HTTPException:
        if isinstance(exc, httpx.HTTPStatusError):
            code = exc.response.status_code
            if code == 403:
                return HTTPException(
                    status_code=502,
                    detail="SEC EDGAR returned 403 Forbidden. Check SEC_USER_AGENT in your .env.",
                )
            if code == 404:
                return HTTPException(
                    status_code=404,
                    detail="Filing URL was not found on SEC EDGAR (404).",
                )
            return HTTPException(
                status_code=502,
                detail=f"Upstream SEC EDGAR error ({code}). Please try again later.",
            )
        return HTTPException(
            status_code=502,
            detail=f"Could not reach SEC EDGAR: {exc}",
        )

    @app.post("/api/v1/analyze", dependencies=[Depends(require_access_key)])
    def analyze_ticker(body: AnalyzeTickerRequest) -> dict[str, object]:
        ticker = body.ticker.strip().upper()
        if not ticker:
            raise HTTPException(status_code=400, detail="Ticker symbol cannot be empty.")
        try:
            run = svc.analyze_ticker(
                ticker=ticker,
                proxy_year=body.proxy_year,
                prompt_version=body.prompt_version,
                force_refresh=body.force_refresh,
            )
        except (EdgarError, ParsingError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except LLMProviderError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except httpx.HTTPError as exc:
            raise _map_upstream_http_error(exc) from exc
        return serialize_run(run)

    @app.post("/api/v1/analyze/url", dependencies=[Depends(require_access_key)])
    def analyze_url(body: AnalyzeUrlRequest) -> dict[str, object]:
        if not body.url.strip():
            raise HTTPException(status_code=400, detail="SEC EDGAR filing URL cannot be empty.")
        try:
            run = svc.analyze_url(
                url=body.url,
                ticker=body.ticker,
                prompt_version=body.prompt_version,
                force_refresh=body.force_refresh,
            )
        except (EdgarError, ParsingError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except LLMProviderError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except httpx.HTTPError as exc:
            raise _map_upstream_http_error(exc) from exc
        return serialize_run(run)

    @app.post("/api/v1/analyze/upload", dependencies=[Depends(require_access_key)])
    async def analyze_upload(
        file: UploadFile = File(...),  # noqa: B008
        ticker: str = Form(default="UPLOAD"),
        prompt_version: str = Form(default="v1"),
        force_refresh: bool = Form(default=False),
    ) -> dict[str, object]:
        html_bytes = await file.read()
        if not html_bytes.strip():
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        html = html_bytes.decode("utf-8", errors="replace")
        filing = svc.build_uploaded_filing_metadata(
            filename=file.filename or "proxy.html",
            html_bytes=html_bytes,
            ticker=ticker,
        )
        try:
            run = svc.analyze_html(
                html=html,
                filing=filing,
                prompt_version=prompt_version,
                force_refresh=force_refresh,
            )
        except (ParsingError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except LLMProviderError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return serialize_run(run)

    @app.get("/api/v1/runs", dependencies=[Depends(require_access_key)])
    def list_runs(limit: int = 20) -> list[dict[str, object]]:
        runs = repo.list_runs(limit=limit)
        return [
            {
                "run_id": r.audit.run_id,
                "ticker": r.filing.ticker,
                "company_name": r.filing.company_name,
                "filing_date": r.filing.filing_date.isoformat(),
                "provider": r.audit.provider,
                "fallback_used": r.audit.fallback_used,
                "created_at": r.audit.created_at.isoformat(),
            }
            for r in runs
        ]

    @app.get("/api/v1/runs/{run_id}", dependencies=[Depends(require_access_key)])
    def get_run(run_id: str) -> dict[str, object]:
        run = repo.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail=f"Run {run_id!r} not found.")
        return serialize_run(run)

    @app.get("/api/v1/runs/{run_id}/export.xlsx", dependencies=[Depends(require_access_key)])
    def export_run_excel(run_id: str) -> Response:
        run = repo.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail=f"Run {run_id!r} not found.")
        xlsx_bytes = build_compensation_workbook(
            filing=run.filing,
            rows=run.rows,
            audit=run.audit,
        )
        filename = f"{run.filing.ticker}_{run.filing.filing_date.year}_comp.xlsx"
        return Response(
            content=xlsx_bytes,
            media_type=XLSX_MEDIA_TYPE,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return app


app = create_app()

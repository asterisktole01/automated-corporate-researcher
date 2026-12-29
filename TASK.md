# TASK.md — Phase-by-Phase Execution Checklist

Living task tracker for **AI Corporate Researcher**, aligned with [PLAN.md](PLAN.md) and governed by [AGENT.md](AGENT.md).

> **Rule:** Every phase must pass the mandatory quality gates (`ruff check`, `ruff format --check`, `mypy src tests`, `pytest -m "not live"`) before checking off its **DoD** box.

---

## Phase 0 — Repository Foundation & Quality Guardrails
- [x] Initialize Git repository (`git init`) and add `.gitignore` (Python, `.venv`, `.env`, `data/`, `*.db`, `__pycache__`, `.mypy_cache`, `.ruff_cache`).
- [x] Create `pyproject.toml` and lock dependencies with `uv` (`pydantic`, `pydantic-settings`, `structlog`, `httpx`, `beautifulsoup4`, `lxml`, `openpyxl`, `sqlmodel`, `fastapi`, `uvicorn`, `streamlit`; dev: `pytest`, `mypy`, `ruff`).
- [x] Create `.env.example` with `GEMINI_API_KEY`, `OPENAI_API_KEY`, `SEC_USER_AGENT`, `DATABASE_URL`, and optional `APP_ACCESS_KEY`.
- [x] Scaffold directory layout:
  - `prompts/v1/`
  - `src/corp_researcher/{ingestion,parsing,extraction,verification,finance,storage,export,api,ui}/`
  - `tests/{fixtures,unit,integration}/`
  - `evals/{dataset,reports}/`
- [x] Implement `src/corp_researcher/config.py` (`pydantic-settings`) and `src/corp_researcher/schemas.py` (canonical Pydantic v2 models with `Decimal` money fields & `VerificationStatus` enum).
- [x] Configure `ruff`, `mypy --strict`, and `pytest` markers (`live`) in `pyproject.toml`.
- [x] Add a baseline smoke test in `tests/unit/test_schemas.py`.
- [x] **DoD:** `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src tests`, and `uv run pytest -m "not live"` all pass cleanly.

---

## Phase 1 — Deterministic SEC EDGAR Ingestion & HTML Parser (No LLM Yet)
- [ ] Build `src/corp_researcher/ingestion/` module:
  - [ ] Ticker → CIK resolver (SEC `company_tickers.json` with local caching).
  - [ ] Filing resolver preferring the latest `DEF 14A/A` amendment over `DEF 14A` for a proxy year.
  - [ ] Rate-limited `httpx` client (`<= 10 req/sec`) with mandatory `User-Agent` header.
  - [ ] Local disk cache for raw HTML filings keyed by `(cik, accession_number)`.
- [ ] Collect and freeze 5–7 real public `DEF 14A` HTML excerpts in `tests/fixtures/` covering the edge cases in `PLAN.md` Section 4:
  - [ ] Spacer `$` columns / `colspan` / `rowspan` headers
  - [ ] Decoy / lookalike ("Realized Pay" / "Target Pay") tables
  - [ ] Footnote-heavy rows (retention grant, severance, sign-on bonus)
  - [ ] Mid-year CEO / Co-CEO / Former NEO rows
  - [ ] Dash / blank / `N/A` zero cells
  - [ ] `(in thousands)` scaling and/or foreign currency
  - [ ] Smaller Reporting Company (SRC) 2-year abbreviated table
- [ ] Build `src/corp_researcher/parsing/` module:
  - [ ] HTML `<table>` grid normalizer (expand `colspan`/`rowspan`, merge `$` + number cells, drop empty columns, stitch split tables).
  - [ ] Decoy-table scorer using required Item 402 header keywords.
  - [ ] Unit multiplier & currency detector (`1`, `1000`, `1000000`, `USD`/`EUR`/`CAD`/`GBP`).
  - [ ] Superscript-to-footnote linker preserving raw markers and attaching footnote text below the table.
- [ ] Write unit tests in `tests/unit/` for every parser helper and fixture.
- [ ] **DoD:** All 7 edge-case fixtures parse cleanly into normalized grids + linked footnotes with `>= 90%` unit test coverage on `parsing/` and zero live network calls.

---

## Phase 2 — iXBRL Anchor, Verification Engine & Finance Calculator
- [ ] Implement PvP iXBRL tag extractor in `parsing/` to pull `PeoTotalSummaryCompTableAmt` (and average non-PEO NEO total when available).
- [ ] Build `src/corp_researcher/verification/` (pure Python, `Decimal` only, zero LLM/HTTP imports):
  - [ ] Horizontal sum invariant check (`±$1` rounding tolerance).
  - [ ] Cross-table iXBRL reconciliation check against extracted CEO SCT Total.
  - [ ] Unit-magnitude sanity check (e.g., flag CEO salary `< $10,000` with `unit_multiplier == 1` unless `$1 salary` footnote exists).
  - [ ] Confidence router assigning `VERIFIED`, `NEEDS_REVIEW`, or `FAILED` with diagnostic flag reasons.
- [ ] Build `src/corp_researcher/finance/` (pure Python, `Decimal` only):
  - [ ] Glass Lewis-style **Granted Pay** calculator (`Base Salary + STI + Grant-Date Equity`, excluding pension/NQDC/severance).
  - [ ] YoY % delta & spike flagger (e.g., `> 25%` jump).
- [ ] Write exhaustive unit tests covering rounding tolerances, mismatches, missing PvP tags, mid-year CEOs, and `in thousands` scaling.
- [ ] **DoD:** `100%` unit test coverage on `verification/` and `finance/`, all quality gates pass.

---

## Phase 3 — Structured LLM Extractor & Offline Eval Harness
- [ ] Define `LLMClient` `Protocol` in `src/corp_researcher/extraction/base.py`.
- [ ] Create versioned prompt templates:
  - [ ] `prompts/v1/sct_mapper.md` — maps cleaned column headers to canonical Pydantic schema.
  - [ ] `prompts/v1/footnote_classifier.md` — classifies footnote anomalies (`retention`, `severance`, `sign-on`, `discretionary`, `restated`) with verbatim quotes.
- [ ] Implement provider adapters:
  - [ ] `gemini_client.py` (Google Gemini Free Tier, structured JSON output).
  - [ ] `openai_client.py` (OpenAI API automatic fallback, structured JSON output).
- [ ] Implement orchestrator with bounded backoff and automatic `429` / `503` / timeout failover (`fallback_used=True` logged in audit metadata).
- [ ] Build offline integration tests in `tests/integration/` using mock `LLMClient` adapters against frozen fixtures.
- [ ] Create gold-labeled benchmark dataset (5–10 filings) in `evals/dataset/`.
- [ ] Build `evals/run.py` reporting:
  - [ ] Numeric Field Exact Match Rate (target `>= 98%` on verified rows)
  - [ ] Schema Validity Rate (target `100%`)
  - [ ] Footnote Anomaly Flag Recall (target `>= 90%`)
  - [ ] Citation Grounding / Hallucination Rate (target `<= 2%`)
  - [ ] Latency & token usage per filing
- [ ] Run initial live eval benchmark and save report to `evals/reports/`.
- [ ] **DoD:** Mocked integration tests pass in CI; live eval meets target thresholds and baseline report is saved.

---

## Phase 4 — Persistence Layer & Audit-Ready Excel Exporter
- [ ] Implement `src/corp_researcher/storage/`:
  - [ ] SQLModel/SQLAlchemy tables for filings, extraction runs, compensation rows, flags, and audit metadata (`model_used`, `prompt_version`, `fallback_used`, latency, tokens).
  - [ ] `Repository` interface supporting **SQLite** locally (`:memory:` in tests) and **Supabase PostgreSQL** via `DATABASE_URL`.
  - [ ] Cache-first lookup by `(cik, accession_number, prompt_version)` to protect Gemini Free Tier quota.
- [ ] Implement `src/corp_researcher/export/excel.py` (`openpyxl`):
  - [ ] `Summary_Comp` tab (normalized SCT, reported vs. recomputed totals, variance, color-coded status badge).
  - [ ] `Granted_Pay` tab (live Excel formulas for Granted Pay & YoY % change, excluded items column).
  - [ ] `Flags_&_Review` tab (flagged rows only, anomaly categories, verbatim footnote quotes).
  - [ ] `Audit_Trail` tab (CIK, accession number, EDGAR URL, iXBRL match status, provider/model, prompt version, timestamp).
- [ ] Write unit tests verifying DB caching/upserts (in-memory SQLite) and `.xlsx` sheet names, formulas, and styling.
- [ ] **DoD:** Exported `.xlsx` opens cleanly with accurate formulas, and repeat runs hit the DB cache without invoking the LLM.

---

## Phase 5 — External Web Application (FastAPI + Streamlit) & Deployment
- [ ] Build `src/corp_researcher/api/` (FastAPI):
  - [ ] `GET /health`
  - [ ] `POST /api/v1/analyze` (by Ticker/CIK or uploaded public `DEF 14A` HTML)
  - [ ] `GET /api/v1/runs` & `GET /api/v1/runs/{run_id}`
  - [ ] `GET /api/v1/runs/{run_id}/export.xlsx`
  - [ ] Optional `APP_ACCESS_KEY` header gate for public deployments.
- [ ] Build `src/corp_researcher/ui/app.py` (Streamlit):
  - [ ] Ticker/CIK input & file upload tab.
  - [ ] Cached run history selector.
  - [ ] Interactive `Summary_Comp` & `Granted_Pay` preview tables with color-coded status indicators.
  - [ ] Expandable `Flags_&_Review` footnote citations & `Audit_Trail` summary.
  - [ ] One-click **Download Excel Workbook (`.xlsx`)** button.
- [ ] Create deployment configs:
  - [ ] Multi-stage `Dockerfile` (`python:3.13-slim`, `uv sync --frozen --no-dev`, non-root user, healthcheck).
  - [ ] `docker-compose.yml` (`api` on `:8000`, `ui` on `:8501`).
  - [ ] `.replit` configuration (dynamic `$PORT`, Replit Secrets documentation).
- [ ] Run end-to-end & container smoke test (`docker compose up --build`, `/health`, fixture run, `.xlsx` download check).
- [ ] **DoD:** Both services boot cleanly in Docker, pass smoke tests, and produce a valid downloadable `.xlsx` workbook.

---

## Phase 6 — Prior-Year Drift & Peer Group Benchmarking (Stretch)
- [ ] Implement prior-year drift check comparing overlapping Year `T-1` rows against previously cached proxy filings to surface restatements/shifts.
- [ ] Add deterministic CD&A section slicing + structured LLM extraction (`prompts/v1/peer_group.md`) for:
  - [ ] Self-selected Peer Group list
  - [ ] STI/LTI performance metrics & weights
- [ ] Append `Peer_Group` tab to the downloadable `.xlsx` workbook and add peer-group preview to Streamlit.
- [ ] Add fixture tests and eval cases for peer-group extraction.
- [ ] **DoD:** Drift flags and peer-group extraction pass tests and export cleanly to Excel.

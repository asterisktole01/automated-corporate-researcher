# PLAN.md — AI Corporate Researcher (DEF 14A Executive Compensation Extractor & Verifier)

## 1. Executive Summary & Problem Statement

Quantitative Research Associates evaluating executive pay and corporate governance spend hours every proxy season performing repetitive, error-prone manual workflows across 80–150 page public **SEC Form DEF 14A** proxy statements:

1. Locating the **Summary Compensation Table (SCT)** while avoiding decoy "Realized Pay" or "Target Pay" tables.
2. Cleaning messy filing-agent HTML, interpreting footnote adjustments (retention grants, severance, mid-year CEO transitions), and normalizing units (`in thousands`, FX).
3. Calculating **Granted Pay** (Base Salary + Short-Term Incentives + Grant-Date Equity, excluding pension/NQDC/severance) and flagging year-over-year anomalies.
4. Cross-checking numbers during peer review and preparing structured Excel workbooks for analyst assessment.
5. Reading dense **Compensation Discussion & Analysis (CD&A)** prose to extract peer groups, incentive metrics/weights, and discretionary committee overrides.

### Project Goal
Build **AI Corporate Researcher**: a deployable, external-ready AI engineering application (**FastAPI + Streamlit**, packaged via **Docker** with **Replit** compatibility) that automates this end-to-end workflow using **strictly public SEC EDGAR filings** and outputs both an interactive verification dashboard and a **one-click downloadable audit-ready Excel workbook (`.xlsx`)**.

> **Compliance & Scope Boundary:** This tool operates **exclusively on public SEC EDGAR filings** (`DEF 14A`, `DEF 14A/A`) or user-uploaded public filings. Zero proprietary employer tools, non-public methodologies, or confidential client data are ingested or stored.

---

## 2. Key Architectural Decisions

### 2.1 Hybrid Determinism (No Vector RAG)
A core AI engineering principle of this project is **using deterministic code wherever possible and structured LLM extraction only where semantics are ambiguous** — intentionally avoiding vector RAG:

| Task | Technique | Why |
|---|---|---|
| **Summary Compensation Table (SCT) Extraction** | Deterministic HTML Grid Normalizer + Structured LLM Outputs (Pydantic v2) | Chunking HTML tables into vector embeddings destroys row/column alignment and causes silent numeric errors. Deterministic parsing + schema-constrained extraction preserves exact structure. |
| **Financial Math & Verification** | 100% Pure Python (No LLM) | LLMs are never trusted to add, scale, or reconcile numbers. Python enforces horizontal sum checks, iXBRL cross-checks, and Granted Pay math. |
| **Footnote & CD&A Targeted Extraction** | Deterministic Section Slicer + Structured LLM Outputs | Linking exact footnote blocks or targeted CD&A sections (e.g., Peer Group list) directly into a strict Pydantic schema is simpler, cheaper, and more verifiable than maintaining a vector index. |

### 2.2 LLM Provider Strategy (Free-Tier Resilient)
- **Primary Provider:** **Google Gemini API (Free Tier / Google AI Studio)** — e.g., `gemini-2.5-flash` (configurable via env var) with structured JSON output mode.
- **Automatic Fallback Provider:** **OpenAI API** — e.g., `gpt-4o-mini` (configurable via env var).
- **Resilience Design:** Both providers implement a shared Python `LLMClient` `Protocol`. On HTTP `429` (Free Tier RPM/RPD exhaustion), `503`, or timeout, the orchestrator applies exponential backoff and automatically fails over to OpenAI while recording which model served the request in the audit metadata.

### 2.3 Storage & Persistence Strategy (SQLite Local → Supabase Postgres Deployed)
We **do** persist extracted results and run metadata — not as dead data, but for three concrete engineering reasons:
1. **Quota & Rate-Limit Protection:** Caching parsed filings and verified extractions avoids burning Gemini Free Tier daily quotas or hammering SEC EDGAR when re-running the same ticker.
2. **Quant Analysis Value:** Enables **prior-year drift checks** (comparing Year $T-1$ across consecutive proxy filings) and **cross-company peer group benchmarking**.
3. **Observability & Auditability:** Tracks `model_used`, `prompt_version`, `verification_status`, latency, and token usage per run.

- **Architecture:** SQLAlchemy / SQLModel behind a clean `Repository` interface driven by a single `DATABASE_URL` env var.
  - **Local dev & `pytest`:** SQLite (`sqlite:///./data/researcher.db` / `:memory:` for tests) — zero external dependencies.
  - **External deployment (Docker / Replit):** Free-tier **Supabase PostgreSQL** (`postgresql+psycopg://...`) — persists across Replit/container restarts and supports multi-user access.
  - *Why not BigQuery?* BigQuery is an OLAP warehouse optimized for multi-terabyte batch analytics, not low-latency transactional app caching and upserts.

### 2.4 Web Application & Export UX
- **Backend:** **FastAPI** — exposes typed REST endpoints (`/api/v1/analyze`, `/api/v1/runs/{run_id}`, `/api/v1/runs/{run_id}/export.xlsx`, `/health`).
- **Frontend:** **Streamlit** — clean analyst workspace where users enter a Ticker/CIK (or upload a public `DEF 14A` HTML file), inspect extracted compensation rows color-coded by verification status (`VERIFIED` / `NEEDS_REVIEW` / `FAILED`), expand source footnote citations, and click **Download Excel Workbook (`.xlsx`)** directly from the UI.

---

## 3. System Architecture

```mermaid
flowchart TD
    UI["Streamlit Web UI (Preview Tables, Flags & Download .xlsx)"] --> API["FastAPI Service (REST API + Auth Gate)"]
    API --> CACHE["Repository Layer (SQLite Local / Supabase Postgres)"]
    API --> ING["SEC EDGAR Ingestion (httpx + Rate Limiter + Disk Cache)"]
    ING --> PARSE["Deterministic HTML Parser (Grid Normalizer + Decoy Scorer + Footnote Linker)"]
    ING --> IXBRL["iXBRL PvP Extractor (PEO SCT Total Anchor)"]
    PARSE --> LLM["LLM Orchestrator (Gemini Free Tier -> OpenAI Fallback, Pydantic v2)"]
    LLM --> VER["Pure-Python Verification Engine (Horizontal Sum + iXBRL Match + Unit Sanity)"]
    IXBRL --> VER
    VER --> FIN["Finance Calculator (Granted Pay + YoY Spike Flags)"]
    FIN --> CACHE
    FIN --> XLS["Audit-Ready Excel Exporter (openpyxl Multi-Tab .xlsx)"]
    XLS --> UI
```

### Repository & Package Layout

```text
ai-corporate-researcher/
├── AGENT.md                        # Anti-vibe-coding engineering constitution
├── PLAN.md                         # This project blueprint & milestone tracker
├── pyproject.toml                  # uv-managed dependencies, ruff, mypy, pytest config
├── uv.lock                         # Reproducible lockfile
├── .env.example                    # Required environment variables (no secrets)
├── Dockerfile                      # Multi-stage production container (Python 3.13 + uv)
├── docker-compose.yml              # Local/company one-command stack (FastAPI + Streamlit)
├── .replit                         # Replit deployment entrypoint
├── prompts/
│   └── v1/
│       ├── sct_mapper.md           # Versioned system/user prompt for SCT mapping
│       └── footnote_classifier.md  # Versioned prompt for footnote anomaly tagging
├── src/
│   └── corp_researcher/
│       ├── config.py               # pydantic-settings typed configuration
│       ├── schemas.py              # Canonical Pydantic v2 domain models
│       ├── ingestion/              # SEC EDGAR client, CIK resolver, rate limiter, cache
│       ├── parsing/                # HTML grid normalizer, decoy scorer, footnotes, iXBRL
│       ├── extraction/             # LLMClient Protocol, Gemini & OpenAI adapters, failover
│       ├── verification/           # Math invariants, iXBRL cross-check, status router
│       ├── finance/                # Granted Pay formulas & YoY anomaly rules
│       ├── storage/                # SQLModel/SQLAlchemy models & Repository interface
│       ├── export/                 # openpyxl multi-tab Excel workbook generator
│       ├── api/                    # FastAPI app, routes, healthcheck, error handlers
│       └── ui/                     # Streamlit analyst dashboard & Excel download flow
├── tests/
│   ├── fixtures/                   # Frozen real SEC DEF 14A HTML snippets (edge cases)
│   ├── unit/                       # Pure deterministic unit tests (zero network)
│   ├── integration/                # End-to-end pipeline tests with mocked LLM/EDGAR
│   └── conftest.py
└── evals/
    ├── dataset/                    # Gold-labeled DEF 14A ground truth JSON files
    ├── run.py                      # Offline LLM evaluation harness & metrics reporter
    └── reports/                    # Versioned eval run summaries (accuracy/recall logs)
```

---

## 4. Edge-Case Handling Matrix

Every real-world SEC proxy quirk must have an explicit deterministic or schema-level defense plus a dedicated regression fixture in `tests/fixtures/`:

| # | Edge Case | Mitigation Strategy |
|---|---|---|
| 1 | **HTML table chaos** (`colspan`/`rowspan`, separate `$` columns, page-break splits) | Expand spans into a normalized 2D grid via `beautifulsoup4`/`lxml`, merge standalone currency symbols with adjacent numbers, drop empty spacer columns, and stitch `Table Continued` blocks. |
| 2 | **Decoy / lookalike tables** ("Realized Pay", "Target Pay" inside CD&A) | Score every `<table>` using mandatory Item 402 header keywords (`Summary Compensation Table`, `Non-Equity Incentive`, `All Other Compensation`) and rank candidates before extraction. |
| 3 | **Footnote-driven adjustments** (retention grants, severance, option repricing) | Preserve superscript markers (`(1)`, `(a)`, `*`) in cell metadata, pair them with footnote paragraphs immediately following the table, and classify anomalies with mandatory verbatim quotes. |
| 4 | **Mid-year CEO / Co-CEOs / Former NEOs** | Allow multiple CEO rows per fiscal year in the schema; detect role modifiers (`Former`, `Interim`, `Retired`, `Co-CEO`) and flag partial-year tenure for review. |
| 5 | **Zero / Dash / Blank ambiguity** (`—`, `-`, `$—`, `N/A`, empty cell) | Parse known zero tokens to `Decimal("0")` while preserving `raw_text`; any unparseable non-empty string fails validation instead of silently becoming `0`. |
| 6 | **Units & currency scaling** (`($ in thousands)`, foreign issuers in EUR/CAD/GBP) | Extract `unit_multiplier` (`1`, `1000`, `1000000`) and `currency` from table headers/captions; run a sanity check flagging implausible CEO salaries (e.g., `< $10,000` when `unit_multiplier == 1` without a `$1 salary` footnote). |
| 7 | **Amendments & Smaller Reporting Companies (SRCs)** | Automatically prefer the latest `DEF 14A/A` for a proxy year when available; treat `option_awards` and `pension_nqdc` columns as optional for 2-year SRC disclosures. |
| 8 | **Image-embedded tables (`<img>`)** | Some filers embed compensation tables/charts as unselectable images. Detect candidate sections containing `<img>` with no matching HTML `<table>` and explicitly route to `NEEDS_REVIEW` (`image_based_table_detected`), keeping the door open for an optional Gemini Vision fallback. |
| 9 | **Non-standard table titles** | Companies use varied headings above the official table. Score candidate `<table>` elements primarily by mandatory **Item 402 column headers** (`Salary`, `Bonus`, `Stock Awards`, `Non-Equity Incentive`, `All Other Compensation`, `Total`) rather than relying solely on the title string. |

---

## 5. Verification & Accuracy Architecture

No extracted row is presented as final without passing four programmatic verification checks:

1. **Horizontal Sum Invariant:**
   $$\text{Salary} + \text{Bonus} + \text{Stock} + \text{Option} + \text{Non-Equity} + \text{Pension/NQDC} + \text{All Other} = \text{Reported Total} \quad (\pm \$1 \text{ rounding tolerance})$$
2. **Cross-Table iXBRL Reconciliation:**
   Extract `PeoTotalSummaryCompTableAmt` from the filing's iXBRL-tagged **Pay Versus Performance (PvP)** table and assert exact equality with the extracted CEO's SCT Total.
3. **Prior-Year Restatement / Drift Check (when prior filing is cached):**
   Compare overlapping Year $T-1$ values against the prior proxy filing in the database and flag unexpected shifts.
4. **Confidence Routing:**
   - **`VERIFIED`** — Horizontal sum passes, iXBRL anchor matches (when PvP is present), and no anomaly triggers fire.
   - **`NEEDS_REVIEW`** — Minor rounding discrepancy, missing iXBRL anchor, YoY pay spike `> 25%`, partial-year CEO, or footnote contains anomaly keywords (`retention`, `severance`, `sign-on`, `restated`, `discretionary`).
   - **`FAILED`** — Sum mismatch beyond tolerance or unparseable numeric cells; blocks silent pass-through and surfaces exact diagnostic HTML snippet.

---

## 6. 4-Layer AI Testing & Evaluation Strategy

To eliminate vibe coding, changes must pass all applicable layers:

1. **Layer 1 — Unit Tests (`tests/unit/`):** Fast, deterministic `pytest` suite covering HTML normalization, numeric/dash/unit parsing, Granted Pay formulas, verification invariants, and Excel workbook cell generation. Zero live HTTP calls.
2. **Layer 2 — Golden Fixture Regression Tests (`tests/integration/`):** Frozen real-world SEC `DEF 14A` HTML excerpts covering all 7 edge cases above, run with deterministic mock LLM adapters (`pytest-recording` / canned JSON responses).
3. **Layer 3 — Offline LLM Eval Harness (`evals/run.py`):** Evaluates prompt + model pairs (Gemini Free Tier vs. OpenAI fallback) against gold-labeled proxy filings and reports:
   - **Numeric Field Exact Match Rate** (Target: `>= 98%` on verified rows)
   - **Schema Validity Rate** (Target: `100%`)
   - **Footnote Anomaly Flag Recall** (Target: `>= 90%`)
   - **Citation Grounding / Hallucination Rate** (Target: `<= 2%`)
   - **Latency & Token Cost per Filing**
4. **Layer 4 — End-to-End & Container Smoke Tests:** Builds the Docker image, boots FastAPI + Streamlit, hits `/health`, runs a fixture analysis, and validates the downloaded `.xlsx` file is readable by `openpyxl` with expected sheets and formulas.

---

## 7. Audit-Ready Excel Output Specification (`.xlsx`)

Clicking **Download Excel Workbook** in Streamlit (or calling `/api/v1/runs/{run_id}/export.xlsx`) generates a formatted multi-tab workbook:

1. **`Summary_Comp`** — Full normalized SCT (all NEOs × 3 years), exact reported totals, recomputed totals, variance column, and color-coded status badge (`VERIFIED` green / `NEEDS_REVIEW` amber / `FAILED` red).
2. **`Granted_Pay`** — Glass Lewis-style Granted Pay calculation (`Base + STI + Grant-Date Equity`), explicit excluded components (`Pension/NQDC`, flagged `Severance`), and YoY % change using real Excel formulas (not just static hardcoded numbers).
3. **`Flags_&_Review`** — Actionable analyst queue listing only flagged rows, anomaly categories, YoY spikes, and verbatim footnote excerpts.
4. **`Audit_Trail`** — Filing metadata (Ticker, CIK, Accession Number, Filing Date, SEC EDGAR URL), iXBRL reconciliation result, LLM provider/model used, prompt version, and run timestamp.

---

## 8. External Deployment Strategy (Docker Primary + Replit Secondary)

### Docker (Primary — Company / Cloud / Local)
- Multi-stage `Dockerfile` based on `python:3.13-slim` + `uv sync --frozen --no-dev`.
- Runs as a non-root user with `/health` check.
- `docker-compose.yml` launches `api` (FastAPI on `:8000`) and `ui` (Streamlit on `:8501`) with shared volume or `DATABASE_URL` pointing to Supabase Postgres.
- Compatible with AWS ECS/App Runner, Google Cloud Run, Fly.io, Railway, Render, or internal company VMs.

### Replit (Secondary — Instant Shareable Demo)
- `.replit` script boots FastAPI (localhost background) and Streamlit bound to `0.0.0.0:$PORT`.
- Secrets stored in Replit Secrets (`GEMINI_API_KEY`, `OPENAI_API_KEY`, `SEC_USER_AGENT`, `DATABASE_URL`, optional `APP_ACCESS_KEY`).

### Operational Security
- All secrets via environment variables validated by `pydantic-settings` (never committed).
- Optional lightweight API key / passcode gate (`APP_ACCESS_KEY`) when deployed publicly so external visitors don't exhaust your Gemini/OpenAI quotas.
- Strict compliance with SEC EDGAR Fair Access Policy (`User-Agent: AppName ContactEmail`, max `<= 10 req/sec`).

---

## 9. Phased Delivery Roadmap & Definition of Done (DoD)

### Phase 0 — Repository Foundation & Quality Guardrails
- Initialize `git`, `pyproject.toml` (`uv`), `.gitignore`, `.env.example`, and `src/` + `tests/` + `evals/` skeleton.
- Configure `ruff`, `mypy --strict`, `pytest`, and `structlog`.
- **DoD:** `uv run ruff check .`, `uv run mypy src tests`, and `uv run pytest` all pass on a baseline smoke test.

### Phase 1 — Deterministic SEC EDGAR Ingestion & HTML Parser (No LLM Yet)
- Implement CIK lookup, `DEF 14A` / `DEF 14A/A` resolution, rate-limited `httpx` fetcher, and local filing cache.
- Build HTML table grid normalizer, decoy-table scorer, currency/scale detector, and superscript-to-footnote linker.
- Capture and commit 5–7 frozen real-world `DEF 14A` edge-case fixtures.
- **DoD:** All edge-case fixtures parse cleanly into normalized grids + linked footnotes with `>= 90%` unit test coverage on `parsing/`.

### Phase 2 — iXBRL Anchor, Verification Engine & Finance Calculator
- Parse `PeoTotalSummaryCompTableAmt` from PvP iXBRL tags.
- Implement horizontal sum invariant, iXBRL cross-check, unit sanity check, `VERIFIED`/`NEEDS_REVIEW`/`FAILED` routing, and Granted Pay calculator using `Decimal` arithmetic.
- **DoD:** 100% unit test coverage on verification invariants and Granted Pay math; edge cases (mid-year CEO, `in thousands`, rounding `±$1`, sum mismatch) explicitly verified.

### Phase 3 — Structured LLM Extractor & Offline Eval Harness
- Define `LLMClient` Protocol, implement Google Gemini Free Tier adapter + OpenAI automatic failover adapter with backoff and structured Pydantic v2 parsing.
- Create versioned prompts in `prompts/v1/` (`sct_mapper.md`, `footnote_classifier.md`).
- Build `evals/run.py` against a gold-labeled benchmark set (initial 5–10 filings) and record baseline metrics.
- **DoD:** Offline mocked tests pass in CI; live eval run meets target thresholds (`100%` schema validity, `>= 98%` numeric field match on verified rows) and logs results in `evals/reports/`.

### Phase 4 — Persistence Layer & Audit-Ready Excel Exporter
- Implement SQLModel/SQLAlchemy Repository (`SQLite` local, `Supabase Postgres` via `DATABASE_URL`) caching runs, extracted rows, and audit metadata.
- Build `openpyxl` multi-tab Excel exporter (`Summary_Comp`, `Granted_Pay`, `Flags_&_Review`, `Audit_Trail`) with live Excel formulas and conditional status styling.
- **DoD:** Exported `.xlsx` opens cleanly in Excel/LibreOffice, formulas evaluate accurately, and repeat lookups hit the DB cache without extra LLM calls.

### Phase 5 — External Web Application (FastAPI + Streamlit) & Deployment
- Build FastAPI endpoints (`/api/v1/analyze`, `/api/v1/runs`, `/api/v1/runs/{id}/export.xlsx`, `/health`) and optional access-key gate.
- Build Streamlit dashboard: ticker/file input, cached run history, interactive SCT & Granted Pay preview tables, expandable footnote flags, and **one-click `.xlsx` download button**.
- Create multi-stage `Dockerfile`, `docker-compose.yml`, and `.replit` config.
- **DoD:** `docker compose up --build` starts both services cleanly, passes container smoke test, and successfully analyzes a public ticker end-to-end with downloadable `.xlsx`.

### Phase 6 — Prior-Year Drift & Peer Group Benchmarking (Stretch)
- Compare overlapping Year $T-1$ values against previously cached proxy filings to automatically surface restatements or methodology shifts.
- Add deterministic CD&A section slicing + structured extraction for the company's **self-selected Peer Group** list and **STI/LTI performance metrics**, appending a `Peer_Group` tab to the downloadable `.xlsx` workbook.
- **DoD:** Prior-year drift flags and peer-group extraction pass fixture tests and export cleanly to Excel.

# Automated Corporate Researcher

Automated **SEC Form DEF 14A** executive compensation extractor, verifier, and audit-ready Excel exporter built with **Python 3.13, FastAPI, Streamlit, Docker, and structured LLM extraction** (Google Gemini Free Tier primary with automatic OpenAI failover).

> **Compliance Note:** This tool operates **exclusively on public SEC EDGAR filings** (`DEF 14A`, `DEF 14A/A`) or user-uploaded public HTML filings. It does not ingest or store any proprietary, confidential, or non-public data.

---

## Screenshots

### Web Application
![AI Corporate Researcher Web App](docs/img/web_app.png)

### Analyzed DEF 14A Output (Summary Comp, Granted Pay & Excel Export)
![Analyzed DEF 14A Results](docs/img/analyzed_def14a.png)

### Mobile View
| Menu & Navigation | Results & Excel Export |
| :---: | :---: |
| ![Mobile View Menu](docs/img/mobile_view_menu.png) | ![Mobile View Excel Export](docs/img/mobile_view_excel.png) |

---

## Why This Project Exists

Reviewing executive compensation across 80–150 page proxy statements is repetitive and error-prone. **AI Corporate Researcher** automates the core workflow while keeping **financial math 100% deterministic**:

- **No Vector RAG on numeric tables** — chunking HTML tables breaks row/column alignment.
- **Zero LLM arithmetic** — Python (`decimal.Decimal`) handles unit scaling, horizontal row-sum checks, iXBRL cross-checks, and Granted Pay formulas.
- **LLM only for ambiguous semantics** — maps inconsistent column headers to strict Pydantic v2 schemas and classifies footnote anomalies (`retention`, `severance`, `sign-on`, `discretionary`, `restated`) with verbatim source quotes.

---

## Key Features (v1.0 — Phases 0–5)

- **3 Ways to Analyze:**
  - **By Stock Ticker** (resolves CIK & prefers latest `DEF 14A/A` amendment over `DEF 14A`)
  - **By SEC EDGAR URL** (accepts both `/Archives/edgar/data/...` and Inline XBRL viewer `/ix?doc=/Archives/...` URLs; restricted strictly to `https://www.sec.gov` to prevent SSRF)
  - **By Public HTML Upload**
- **Deterministic HTML Parser:** Expands `colspan`/`rowspan`, merges currency spacer columns (`$`), rejects decoy tables (e.g., *Realized Pay* / *Outstanding Equity Awards*), detects image-embedded tables (`image_based_table_detected`), detects `(in thousands)` / `CAD` / `EUR` / `GBP`, and links superscript footnotes.
- **Verification Engine (`VERIFIED` / `NEEDS_REVIEW` / `FAILED`):**
  - Horizontal sum invariant (`±$1`, or `±$2` when scaled in thousands)
  - Pay-vs-Performance **iXBRL** anchor reconciliation (`PeoTotalSummaryCompTableAmt`)
  - Low-CEO-salary unit sanity check & partial-year/interim/former CEO detection
  - Footnote anomaly keyword & YoY spike flagging
- **Free-Tier Resilient LLM Orchestrator:** Google Gemini API (`gemini-3.5-flash-lite`) primary with exponential backoff and automatic failover to OpenAI (`gpt-4o-mini` with strict `json_schema` outputs) on `429`/`503`/timeout, logging exact `fallback_reason` diagnostics.
- **Cache-First Persistence:** SQLite locally (and in tests) / **Supabase PostgreSQL** (`psycopg` v3) in production via `DATABASE_URL`, with automatic password URL-encoding and graceful SQLite fallback if unreachable.
- **Frosted Glassmorphism UI & Access Gate:** Responsive Web + Mobile Streamlit interface ([Figma Design](https://www.figma.com/design/w4mYijDZ0FbsyvlUsU09A7)), optional `APP_ACCESS_KEY` workspace lock, friendly guided validation warnings, and Streamlit's Deploy toolbar disabled.
- **One-Click Audit-Ready Excel Export (`.xlsx`):**
  1. `Summary_Comp` — normalized SCT with live `=SUM(...)` and variance formulas + color-coded status badges
  2. `Granted_Pay` — Glass Lewis-style Granted Pay (`Salary + Bonus + STI + Stock + Option`, excluding pension/NQDC & all other comp)
  3. `Flags_&_Review` — flagged rows only with anomaly reasons and verbatim footnote quotes
  4. `Audit_Trail` — filing metadata, EDGAR URL, iXBRL match status, provider/model, prompt version, latency, and tokens

---

## Architecture

```mermaid
flowchart LR
    UI["Streamlit UI (:8501)"] --> API["FastAPI REST API (:8000)"]
    API --> DB["Cache Repository (SQLite / Supabase Postgres)"]
    API --> ING["SEC EDGAR Client (Rate-Limited + Disk Cache)"]
    ING --> PARSE["Deterministic HTML Parser + iXBRL PvP Anchor"]
    PARSE --> LLM["Gemini Free Tier -> OpenAI Fallback (Pydantic v2)"]
    LLM --> VER["Pure-Python Verification & Granted Pay (Decimal)"]
    VER --> DB
    VER --> XLS["4-Tab Excel Exporter (openpyxl)"]
    XLS --> UI
```

---

## Quickstart

### 1. Configure Environment
```powershell
Copy-Item .env.example .env
```
Update `.env` with:
- `GEMINI_API_KEY` (required for live analysis)
- `OPENAI_API_KEY` (optional automatic fallback)
- `SEC_USER_AGENT="AICorporateResearcher your.email@example.com"` (required by SEC Fair Access Policy)
- `DATABASE_URL` (defaults to local SQLite; swap in Supabase PostgreSQL for cloud deployment)
- `APP_ACCESS_KEY` (optional `X-API-Key` header gate for public deployments)

### 2A. Run with Docker Compose (Recommended)
Builds and shares the named image `ai-corporate-researcher:0.1.0`:
```powershell
docker compose up --build
```
- **Streamlit UI:** `http://localhost:8501`
- **FastAPI Docs:** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/health`

### 2B. Run Locally with `uv`
```powershell
uv sync

# Terminal 1 — FastAPI backend
uv run uvicorn corp_researcher.api.app:app --port 8000

# Terminal 2 — Streamlit frontend
uv run streamlit run src/corp_researcher/ui/app.py
```

### 2C. Deploy on Render (Free Docker Web Service) + Supabase
This repo ships with a single-container [Dockerfile](Dockerfile) + [start.sh](start.sh) that boots **FastAPI (`127.0.0.1:8000`)** and **Streamlit (`0.0.0.0:$PORT`)** together:
1. Create a **Render → New Web Service** connected to your GitHub repo (`Runtime: Docker`, `Instance: Free`).
2. Add environment variables in Render: `GEMINI_API_KEY`, `GEMINI_MODEL` (`gemini-3.5-flash-lite`), `OPENAI_API_KEY` *(optional)*, `SEC_USER_AGENT`, `DATABASE_URL` (use Supabase's **IPv4 Session Pooler** URI `...pooler.supabase.com:5432/postgres`), and `APP_ACCESS_KEY` *(recommended for public URLs)*.
3. Deploy — Render builds the image and automatically initializes the `extraction_runs` table in Supabase on first boot.

### 2D. Deploy on Replit
This repo also includes a `.replit` config. Add your environment variables in **Replit Secrets** and run — FastAPI starts locally and Streamlit binds to `$PORT`.

---

## Testing & Quality Gates

All default tests run offline (zero live SEC/LLM network calls):

```powershell
uv run ruff check .            # Linting
uv run ruff format --check .   # Formatting
uv run mypy src tests          # Strict static typing (mypy --strict)
uv run pytest -m "not live"    # Unit & integration suite (59 tests)
uv run python -m evals.run     # Offline eval harness baseline
```

To run live evals against your configured Gemini/OpenAI keys:
```powershell
uv run python -m evals.run --live
```

---

## Project Structure

```text
ai-corporate-researcher/
├── AGENT.md                  # Engineering constitution (anti-vibe-coding rules)
├── PLAN.md                   # System blueprint & architecture decisions
├── TASK.md                   # Phase-by-phase checklist
├── Dockerfile                # Multi-stage Python 3.13 + uv image
├── docker-compose.yml        # API + UI stack (ai-corporate-researcher:0.1.0)
├── start.sh                  # Single-container entrypoint (FastAPI + Streamlit for Render)
├── .streamlit/config.toml    # Light glassmorphism base theme & minimal toolbar
├── .replit                   # Replit deployment configuration
├── docs/img/                 # Application screenshots
├── prompts/v1/               # Versioned LLM prompt templates
├── src/corp_researcher/
│   ├── ingestion/            # SEC EDGAR client, URL parser, rate limiter, cache
│   ├── parsing/              # HTML grid normalizer, decoy scorer, footnotes, iXBRL
│   ├── extraction/           # LLMClient Protocol, Gemini/OpenAI adapters, failover
│   ├── verification/         # Pure-Python Decimal invariants & status router
│   ├── finance/              # Granted Pay & YoY delta calculations
│   ├── storage/              # SQLModel Repository (SQLite / Supabase Postgres)
│   ├── export/               # Multi-tab openpyxl Excel workbook builder
│   ├── api/                  # FastAPI service & REST endpoints
│   └── ui/                   # Streamlit analyst dashboard
├── tests/                    # Fixtures (incl. real AAPL SCT), unit & integration tests
└── evals/                    # Gold-labeled benchmark dataset & eval harness
```

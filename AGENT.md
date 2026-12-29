# AGENT.md — Engineering Constitution (Anti-Vibe-Coding Rules)

This document governs every human contributor and AI coding agent working in `ai-corporate-researcher`. Its purpose is to **eliminate vibe coding**: no unverified guesswork, no silent hacks, no untested prompt tweaks, and no leaky abstractions.

---

## 1. Prime Directives (Non-Negotiable)

1. **Plan-First, Never Code Blindly**
   - Before writing or editing code, read `PLAN.md` and identify the exact Phase, module, and Definition of Done (DoD) your change serves.
   - If a requirement is ambiguous or conflicts with `PLAN.md`, stop and clarify or update `PLAN.md` first.
2. **Zero LLM Arithmetic**
   - LLMs **must never** add rows, compute Granted Pay, calculate YoY percentages, apply `in thousands` scaling, or verify totals.
   - All financial math uses Python's `decimal.Decimal` inside pure, typed modules (`src/corp_researcher/finance/` and `src/corp_researcher/verification/`).
3. **Zero Silent Failures**
   - Never catch broad exceptions just to return empty lists or default numbers to `0`.
   - Every extracted compensation row must carry an explicit status (`VERIFIED`, `NEEDS_REVIEW`, or `FAILED`), human-readable flag reasons, and the exact source text/footnote citation.
4. **Test-First Edge-Case Discipline (TDD)**
   - Whenever you encounter a real SEC filing edge case (e.g., broken `colspan`, decoy table, mid-year CEO, foreign currency), **first** add a minimal anonymized/public HTML fixture under `tests/fixtures/` and write a failing test reproducing it, **then** implement the fix.
5. **No Live Network Calls in Default Tests**
   - Default `pytest` runs (`tests/unit/` and `tests/integration/`) **must not** call live SEC EDGAR, Gemini, OpenAI, or external databases.
   - Use frozen fixtures, in-memory SQLite (`:memory:`), and deterministic fake/recorded adapters. Any optional live smoke test must be marked `@pytest.mark.live` and skipped by default.
6. **Versioned Prompts & Eval-Gated Changes**
   - Never bury LLM prompts as ad-hoc multiline strings inside business logic. All prompts live in `prompts/v<N>/*.md` and are loaded with explicit version metadata.
   - Any edit to a prompt, Pydantic extraction schema, or model routing **requires** running the offline eval harness (`uv run python -m evals.run`) and recording before/after metrics in `evals/reports/`.
7. **Minimal, Justified Dependencies**
   - Manage all dependencies strictly through `uv add` / `uv remove` with `uv.lock` committed. Do not introduce heavy frameworks or redundant libraries without updating `PLAN.md`.
8. **Strict Compliance & Secret Hygiene**
   - Never commit `.env`, API keys, or proprietary/non-public documents.
   - All SEC EDGAR HTTP calls must include a valid `User-Agent` header (`AppName ContactEmail`) and obey the `<= 10 req/sec` rate limiter.

---

## 2. Architecture Boundaries (Enforced Layer Separation)

Keep modules decoupled so every layer can be unit-tested independently and LLM/DB backends stay swappable:

| Layer | Allowed Dependencies | Strictly Forbidden |
|---|---|---|
| `schemas.py` | `pydantic`, stdlib (`decimal`, `datetime`, `enum`) | HTTP clients, DB engines, LLM SDKs, Streamlit/FastAPI |
| `parsing/` | `beautifulsoup4`, `lxml`, `schemas.py` | Live HTTP calls, LLM SDKs, DB sessions |
| `verification/` & `finance/` | `schemas.py`, stdlib (`decimal`) | **Any** LLM SDK, HTTP client, HTML parser, or DB import |
| `ingestion/` | `httpx`, `config.py`, `schemas.py` | LLM SDKs, Streamlit/FastAPI |
| `extraction/` | `schemas.py`, `config.py`, `prompts/`, Gemini/OpenAI SDKs behind `LLMClient` Protocol | Direct HTML scraping, financial math calculations, Excel writing |
| `storage/` | `sqlmodel`/`sqlalchemy`, `schemas.py`, `config.py` | LLM SDKs, Streamlit UI code |
| `export/` | `openpyxl`, `schemas.py` | HTTP calls, LLM SDKs, DB sessions |
| `api/` | FastAPI + orchestrating services via dependency injection | Raw scraping/SQL inline inside route handlers |
| `ui/` | Streamlit + HTTP calls to FastAPI (or typed service facade) | Direct LLM SDK calls or raw SQL queries |

---

## 3. Coding Standards

- **Python Version:** Python 3.13+.
- **Typing:** Full static type annotations everywhere; `mypy --strict` must pass with zero `# type: ignore` unless accompanied by a brief justification comment.
- **Data Contracts:** Use **Pydantic v2** (`BaseModel`, `ConfigDict(frozen=True)` where appropriate) for all cross-layer payloads and LLM structured outputs.
- **Money & Numbers:** Use `Decimal` (not `float`) for dollar figures and sums to avoid binary floating-point rounding bugs.
- **Configuration:** All env vars defined once in `src/corp_researcher/config.py` via `pydantic-settings`; keep `.env.example` synchronized.
- **Logging:** Use `structlog` with structured key-value fields (`ticker`, `cik`, `filing_date`, `provider`, `model`, `latency_ms`, `status`). Never log API keys or raw secrets.
- **Small, Atomic Changes:** Keep functions focused and diffs scoped to one logical task. Do not opportunistically refactor unrelated modules in the same change.

---

## 4. Standard Agent Execution Loop

Follow this exact loop for every task:

1. **Orient:** Read `PLAN.md` (current phase & DoD) and inspect the target module + existing tests.
2. **Design:** Confirm input/output Pydantic models, edge cases, and failure modes before writing code.
3. **Test First:** Add or update unit/integration tests (and HTML fixtures if parsing-related). Run `pytest` to verify the new test fails for the right reason.
4. **Implement:** Write the minimal, cleanly typed code to satisfy the tests while respecting Section 2 layer boundaries.
5. **Verify Gates:** Run **every** mandatory quality gate in Section 5 and fix all warnings/errors.
6. **Document:** Update `PLAN.md` checkboxes/notes (and `evals/reports/` if prompts or extraction logic changed).

---

## 5. Mandatory Quality Gates

No task or PR may be marked complete until all applicable commands pass cleanly:

```powershell
# 1. Lint check
uv run ruff check .

# 2. Formatting check
uv run ruff format --check .

# 3. Strict static type checking
uv run mypy src tests

# 4. Deterministic unit & integration test suite (no live network)
uv run pytest -m "not live"
```

Additional gates when relevant:
- **Prompt / Schema / LLM Adapter changes:**
  ```powershell
  uv run python -m evals.run
  ```
- **Dockerfile / Deployment changes:**
  ```powershell
  docker compose build
  ```

---

## 6. LLM & Free-Tier Engineering Rules

Because this project uses **Google Gemini Free Tier** as primary and **OpenAI API** as fallback:
- Always route LLM calls through the `LLMClient` Protocol (never instantiate `genai` or `openai` clients inside business logic).
- Every LLM call must enforce:
  1. **Strict Structured Output** validated against a Pydantic v2 schema.
  2. **Bounded Input Size** — pass only cleaned candidate tables + linked footnotes (never dump a raw 150-page HTML file into a prompt).
  3. **Retry + Provider Failover** — handle HTTP `429` / `503` / timeout with bounded backoff, then cleanly fail over to the secondary provider and record `fallback_used=True` in audit metadata.
  4. **Cache-First Lookup** — check the storage repository before invoking the LLM for an already-processed `(cik, accession_number, prompt_version)`.

---

## 7. Anti-Patterns Explicitly Banned

- ❌ Calling `eval()` or trusting LLM-calculated totals/ratios.
- ❌ Introducing vector databases or RAG pipelines — this project intentionally relies on deterministic HTML/section parsing + structured LLM outputs + programmatic verification.
- ❌ Writing monolithic 500-line Streamlit scripts that mix scraping, LLM calls, math, and UI widgets in one file.
- ❌ Silently replacing parse errors or missing cells with `0`.
- ❌ Skipping `mypy` / `ruff` / `pytest` because "it looks right."
- ❌ Committing real secrets, `.env`, or proprietary employer files.

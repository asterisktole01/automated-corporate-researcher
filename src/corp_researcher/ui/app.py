"""Streamlit analyst dashboard for AI Corporate Researcher.

Frosted lavender-white glassmorphism theme with Deep Plum-Charcoal (#2E2640) accents,
crisp 8px-radius controls (no pills, no AI blue), responsive mobile layout, and
Streamlit's Deploy toolbar removed.
"""

from __future__ import annotations

import html
import threading
import time
from urllib.parse import urlparse

import httpx
import streamlit as st
import uvicorn

from corp_researcher.config import get_settings

GLASS_THEME_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap');

:root {
    --bg-start: #ECEAF9;
    --bg-mid: #F6F5FC;
    --bg-end: #E3E0F6;
    --glass-panel: rgba(255, 255, 255, 0.74);
    --glass-card: rgba(255, 255, 255, 0.88);
    --border-subtle: rgba(217, 213, 236, 0.85);
    --ink-primary: #181822;
    --ink-secondary: #5F5E72;
    --accent-primary: #2E2640;
    --accent-hover: #41355A;
}

/* Hide ONLY Streamlit Deploy button, developer menu, and footer.
   NEVER hide [data-testid="stToolbar"], because stExpandSidebarButton lives inside it! */
.stAppDeployButton,
[data-testid="stAppDeployButton"],
.stDeployButton,
[data-testid="stDeployButton"],
[data-testid="stMainMenu"],
#MainMenu,
footer {
    display: none !important;
    visibility: hidden !important;
}

/* Keep collapsed sidebar reopen button (>>) clearly visible and glass-styled */
[data-testid="stExpandSidebarButton"],
[data-testid="stSidebarCollapseButton"] button {
    background: rgba(255, 255, 255, 0.9) !important;
    border: 1px solid var(--border-subtle) !important;
    border-radius: 8px !important;
    color: var(--accent-primary) !important;
    box-shadow: 0 4px 12px rgba(46, 38, 64, 0.08) !important;
}

[data-testid="stExpandSidebarButton"] svg,
[data-testid="stExpandSidebarButton"] span {
    color: var(--accent-primary) !important;
    fill: var(--accent-primary) !important;
}

/* Ambient frosted lavender-mist background */
.stApp {
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
    background: linear-gradient(135deg, var(--bg-start) 0%, var(--bg-mid) 50%, var(--bg-end) 100%);
    color: var(--ink-primary);
}

header[data-testid="stHeader"] {
    background: transparent !important;
}

/* Frosted glass sidebar */
section[data-testid="stSidebar"] {
    background: rgba(255, 255, 255, 0.72) !important;
    backdrop-filter: blur(20px);
    -webkit-backdrop-filter: blur(20px);
    border-right: 1px solid var(--border-subtle);
}

/* Main workspace container */
.block-container {
    max-width: 1180px;
    padding-top: 2rem;
    padding-bottom: 3rem;
}

h1, h2, h3 {
    color: var(--ink-primary) !important;
    letter-spacing: -0.02em;
}

/* Glass cards for forms, metrics, and expanders */
div[data-testid="stMetric"] {
    background: var(--glass-card);
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    border: 1px solid var(--border-subtle);
    border-radius: 14px;
    padding: 14px 16px;
    box-shadow: 0 8px 24px rgba(46, 38, 64, 0.05);
}

div[data-testid="stMetricLabel"] {
    color: var(--ink-secondary) !important;
    font-size: 0.78rem !important;
    font-weight: 500 !important;
}

div[data-testid="stMetricValue"] {
    color: var(--ink-primary) !important;
    font-weight: 700 !important;
}

/* Crisp 8px-radius controls — NO pill shapes, NO blue theme */
.stButton > button,
.stDownloadButton > button,
.stFormSubmitButton > button {
    border-radius: 8px !important;
    font-weight: 600 !important;
    font-size: 0.88rem !important;
    padding: 0.55rem 1.15rem !important;
    border: 1px solid var(--border-subtle) !important;
    transition: background-color 0.15s ease, transform 0.1s ease;
}

.stButton > button[kind="primary"],
.stDownloadButton > button[kind="primary"],
.stFormSubmitButton > button[kind="primary"] {
    background-color: var(--accent-primary) !important;
    color: #FFFFFF !important;
    border-color: var(--accent-primary) !important;
}

.stButton > button[kind="primary"]:hover,
.stDownloadButton > button[kind="primary"]:hover,
.stFormSubmitButton > button[kind="primary"]:hover {
    background-color: var(--accent-hover) !important;
    border-color: var(--accent-hover) !important;
}

.stButton > button[kind="secondary"] {
    background: var(--glass-card) !important;
    color: var(--ink-primary) !important;
}

/* Inputs & selects */
div[data-baseweb="input"] > div,
div[data-baseweb="select"] > div {
    background: rgba(255, 255, 255, 0.94) !important;
    border: 1px solid var(--border-subtle) !important;
    border-radius: 8px !important;
    color: var(--ink-primary) !important;
}

/* Clean rectangular tabs (no pill badges) */
.stTabs [data-baseweb="tab-list"] {
    gap: 8px;
    border-bottom: 1px solid var(--border-subtle);
    padding-bottom: 6px;
}

.stTabs [data-baseweb="tab"] {
    background: rgba(255, 255, 255, 0.72);
    border: 1px solid var(--border-subtle);
    border-radius: 8px !important;
    padding: 6px 14px;
    color: var(--ink-secondary);
    font-weight: 500;
}

.stTabs [aria-selected="true"] {
    background: var(--accent-primary) !important;
    color: #FFFFFF !important;
    border-color: var(--accent-primary) !important;
}

.stTabs [data-baseweb="tab-highlight"] {
    display: none !important;
}

/* Glass table container & expander */
div[data-testid="stDataFrame"],
div[data-testid="stExpander"] {
    background: var(--glass-card);
    border: 1px solid var(--border-subtle);
    border-radius: 14px;
    padding: 6px;
}

/* Crisp square status tags for mobile cards (6px radius — no pills) */
.status-tag {
    display: inline-block;
    padding: 3px 8px;
    border-radius: 6px;
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.03em;
}
.status-verified { background: #E8F5EE; color: #1E6F50; }
.status-review { background: #FBF3E0; color: #8A5A10; }
.status-failed { background: #FBEAEA; color: #9A2F2F; }

.exec-mobile-card {
    background: rgba(255, 255, 255, 0.88);
    border: 1px solid var(--border-subtle);
    border-radius: 14px;
    padding: 14px 16px;
    margin-bottom: 10px;
}

/* Responsive mobile adjustments (phone view <= 768px) */
@media (max-width: 768px) {
    .block-container {
        padding-left: 0.9rem !important;
        padding-right: 0.9rem !important;
        padding-top: 1.2rem !important;
    }
    .stButton > button,
    .stDownloadButton > button {
        width: 100% !important;
    }
    div[data-testid="stHorizontalBlock"] {
        gap: 0.65rem !important;
    }
}
</style>
"""


@st.cache_resource(show_spinner=False)
def _ensure_local_backend(api_base: str) -> bool:
    """Auto-start FastAPI in a background thread if targeting localhost and not yet running."""
    parsed = urlparse(api_base)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8000
    if host not in {"127.0.0.1", "localhost"}:
        return False

    health_url = f"{api_base.rstrip('/')}/health"
    try:
        resp = httpx.get(health_url, timeout=1.5)
        if resp.status_code == 200:
            return True
    except httpx.HTTPError:
        pass

    from corp_researcher.api.app import create_app

    config = uvicorn.Config(create_app(), host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    for _ in range(30):
        try:
            resp = httpx.get(health_url, timeout=1.0)
            if resp.status_code == 200:
                return True
        except httpx.HTTPError:
            time.sleep(0.25)
    return False


def _inject_theme() -> None:
    st.markdown(GLASS_THEME_CSS, unsafe_allow_html=True)


def _headers(api_key: str) -> dict[str, str]:
    return {"X-API-Key": api_key} if api_key.strip() else {}


def _safe_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    timeout: float = 120.0,
    json: dict[str, object] | None = None,
    data: dict[str, object] | None = None,
    files: dict[str, tuple[str, bytes, str]] | None = None,
) -> httpx.Response | None:
    """Execute an HTTP request and surface clean Streamlit errors on failure."""
    try:
        return httpx.request(
            method,
            url,
            headers=headers,
            timeout=timeout,
            json=json,
            data=data,
            files=files,
        )
    except httpx.TimeoutException:
        st.error("Request timed out while waiting for the API. Please try again.")
    except httpx.HTTPError as exc:
        st.error(f"Could not reach the FastAPI backend ({exc}). Is uvicorn running?")
    return None


def _show_api_error(resp: httpx.Response) -> None:
    """Display a friendly, non-technical message instead of raw HTTP JSON."""
    detail = ""
    try:
        payload = resp.json()
        if isinstance(payload, dict) and payload.get("detail"):
            detail = str(payload["detail"]).strip()
    except ValueError:
        detail = resp.text.strip()

    if not detail:
        detail = "Something went wrong while processing your request. Please try again."

    # Gentle warning for user-input mistakes; error banner only for backend/upstream failures
    if resp.status_code in {400, 404, 422}:
        st.warning(detail)
    elif resp.status_code == 401:
        st.warning("Your access key is invalid or expired. Please unlock the workspace again.")
    else:
        st.error(detail)


def _status_badge_html(status: str) -> str:
    cls = {
        "VERIFIED": "status-verified",
        "NEEDS_REVIEW": "status-review",
        "FAILED": "status-failed",
    }.get(status, "status-review")
    label = html.escape(status.replace("_", " "))
    return f'<span class="status-tag {cls}">{label}</span>'


def _render_run(api_base: str, api_key: str, run_payload: dict[str, object]) -> None:
    filing = run_payload["filing"]
    audit = run_payload["audit"]
    rows = run_payload["rows"]
    assert isinstance(filing, dict) and isinstance(audit, dict) and isinstance(rows, list)

    header_left, header_right = st.columns([3, 1])
    with header_left:
        st.subheader(f"{filing['ticker']} — {filing['company_name']} ({filing['form_type']})")

    run_id = str(audit["run_id"])
    export_resp = _safe_request(
        "GET",
        f"{api_base}/api/v1/runs/{run_id}/export.xlsx",
        headers=_headers(api_key),
        timeout=30.0,
    )
    with header_right:
        if export_resp is not None and export_resp.status_code == 200:
            filename = f"{filing['ticker']}_{str(filing['filing_date'])[:4]}_comp.xlsx"
            st.download_button(
                label="Download Excel (.xlsx)",
                data=export_resp.content,
                file_name=filename,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
                use_container_width=True,
            )

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Filing Date", str(filing["filing_date"]))
    col2.metric("LLM Provider", str(audit["provider"]).title())
    col3.metric("Fallback Used", "Yes" if audit["fallback_used"] else "No")
    ixbrl_state = (
        "Matched"
        if audit["ixbrl_reconciled"] is True
        else "Mismatch"
        if audit["ixbrl_reconciled"] is False
        else "Not Tagged"
    )
    col4.metric("iXBRL Check", ixbrl_state)
    if audit.get("fallback_used") and audit.get("fallback_reason"):
        st.caption(f"Fallback trigger: {audit['fallback_reason']}")

    tab_sct, tab_flags, tab_audit = st.tabs(
        ["Summary Comp & Granted Pay", "Flags & Review", "Audit Trail"]
    )

    with tab_sct:
        if rows:
            display_cols = [
                "executive_name",
                "title",
                "fiscal_year",
                "salary",
                "bonus",
                "stock_awards",
                "option_awards",
                "non_equity_incentive",
                "all_other_comp",
                "reported_total",
                "recomputed_total",
                "granted_pay",
                "status",
            ]
            filtered = [
                {k: r.get(k) for k in display_cols if k in r} for r in rows if isinstance(r, dict)
            ]
            st.dataframe(filtered, use_container_width=True, hide_index=True)
        else:
            st.info("No compensation rows extracted.")

    with tab_flags:
        flagged = [
            r
            for r in rows
            if isinstance(r, dict)
            and (r.get("status") != "VERIFIED" or r.get("flag_reasons") or r.get("footnotes"))
        ]
        if not flagged:
            st.success("All extracted rows passed deterministic verification checks.")
        for r in flagged:
            badge = _status_badge_html(str(r.get("status", "NEEDS_REVIEW")))
            st.markdown(
                f'<div class="exec-mobile-card">'
                f"<strong>{html.escape(str(r.get('executive_name', '')))}</strong> "
                f"({html.escape(str(r.get('fiscal_year', '')))}) &nbsp; {badge}"
                f"</div>",
                unsafe_allow_html=True,
            )
            with st.expander("View flag details & footnote citations"):
                st.write("**Flag Reasons:**", r.get("flag_reasons") or "None")
                for fn in r.get("footnotes") or []:
                    st.markdown(
                        f"- **({fn.get('marker')}) [{fn.get('category')}]**: {fn.get('summary')}\n"
                        f"  > *{fn.get('verbatim_quote')}*"
                    )

    with tab_audit:
        st.json({"filing": filing, "audit": audit})


def _require_access_key_gate(expected_key: str | None) -> str:
    """Require an access key in the UI whenever ``APP_ACCESS_KEY`` is configured."""
    if not expected_key:
        return ""

    if st.session_state.get("authenticated_access_key") == expected_key:
        return expected_key

    st.info("This workspace is protected. Enter the access key to continue.")
    with st.form("access_key_form", clear_on_submit=False):
        entered = st.text_input("Access Key", type="password")
        submitted = st.form_submit_button("Unlock", type="primary")
    if submitted:
        if entered == expected_key:
            st.session_state["authenticated_access_key"] = entered
            st.rerun()
        st.error("Invalid access key.")
    st.stop()
    return ""


def main() -> None:
    st.set_page_config(
        page_title="CorpResearcher — DEF 14A Analyzer",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _inject_theme()
    st.title("DEF 14A Compensation Analyzer")

    settings = get_settings()
    _ensure_local_backend(settings.api_base_url)
    active_access_key = _require_access_key_gate(settings.app_access_key)

    with st.sidebar:
        st.markdown("### CorpResearcher")
        api_base = settings.api_base_url
        if settings.app_access_key:
            api_key = active_access_key
            st.markdown(
                '<span class="status-tag status-verified">ACCESS VERIFIED</span>',
                unsafe_allow_html=True,
            )
            if st.button("Lock Workspace", use_container_width=True):
                st.session_state.pop("authenticated_access_key", None)
                st.rerun()
        else:
            api_key = st.text_input("Access Key (optional)", type="password")

        st.divider()
        st.markdown("#### Recent Runs")
        try:
            runs_resp = httpx.get(
                f"{api_base}/api/v1/runs",
                headers=_headers(api_key),
                timeout=10.0,
            )
            recent_runs = runs_resp.json() if runs_resp.status_code == 200 else []
        except httpx.HTTPError:
            recent_runs = []
            st.warning("API unreachable — make sure FastAPI is running.")

        selected_run_id: str | None = None
        if recent_runs:
            options = {
                f"{r['ticker']} ({r['filing_date']}) — {r['run_id']}": r["run_id"]
                for r in recent_runs
            }
            choice = st.selectbox("Open cached run", options=["—", *options.keys()])
            if choice != "—":
                selected_run_id = options[choice]

    tab_ticker, tab_url, tab_upload = st.tabs(["Ticker", "SEC Filing URL", "Upload HTML"])
    active_result: dict[str, object] | None = None

    with tab_ticker:
        c1, c2 = st.columns([2, 1])
        with c1:
            ticker = st.text_input("Stock Ticker (e.g., AAPL, MSFT)", value="AAPL")
        with c2:
            proxy_year = st.number_input(
                "Proxy Year (0 = latest)", min_value=0, max_value=2030, value=0
            )
        force_refresh = st.checkbox("Force refresh (bypass cache)", value=False)
        if st.button("Analyze Filing", type="primary"):
            if not ticker.strip():
                st.warning("Please enter a stock ticker (for example, AAPL or MSFT).")
            else:
                with st.spinner(f"Fetching & analyzing DEF 14A for {ticker.strip().upper()}..."):
                    resp = _safe_request(
                        "POST",
                        f"{api_base}/api/v1/analyze",
                        headers=_headers(api_key),
                        json={
                            "ticker": ticker.strip(),
                            "proxy_year": int(proxy_year) if proxy_year > 0 else None,
                            "force_refresh": force_refresh,
                        },
                        timeout=120.0,
                    )
                    if resp is not None:
                        if resp.status_code == 200:
                            active_result = resp.json()
                        else:
                            _show_api_error(resp)

    with tab_url:
        sec_url = st.text_input(
            "SEC EDGAR Filing URL",
            placeholder=(
                "https://www.sec.gov/Archives/edgar/data/1318605/"
                "000156459022024064/tsla-def14a_20220804.htm"
            ),
        )
        url_ticker = st.text_input("Optional Ticker Label (auto-detected if blank)", value="")
        url_force_refresh = st.checkbox(
            "Force refresh (bypass cache)",
            value=False,
            key="url_force_refresh",
        )
        if st.button("Analyze SEC URL", type="primary"):
            if not sec_url.strip():
                st.warning("Please paste a valid https://www.sec.gov/Archives/edgar/data/... URL.")
            else:
                with st.spinner("Fetching & analyzing DEF 14A from SEC EDGAR..."):
                    resp = _safe_request(
                        "POST",
                        f"{api_base}/api/v1/analyze/url",
                        headers=_headers(api_key),
                        json={
                            "url": sec_url.strip(),
                            "ticker": url_ticker.strip(),
                            "force_refresh": url_force_refresh,
                        },
                        timeout=120.0,
                    )
                    if resp is not None:
                        if resp.status_code == 200:
                            active_result = resp.json()
                        else:
                            _show_api_error(resp)

    with tab_upload:
        uploaded = st.file_uploader("Upload public DEF 14A HTML file", type=["html", "htm"])
        upload_ticker = st.text_input("Label / Ticker", value="UPLOAD")
        if uploaded is not None and st.button("Analyze Uploaded HTML", type="primary"):
            with st.spinner("Parsing & analyzing uploaded HTML..."):
                resp = _safe_request(
                    "POST",
                    f"{api_base}/api/v1/analyze/upload",
                    headers=_headers(api_key),
                    data={"ticker": upload_ticker},
                    files={"file": (uploaded.name, uploaded.getvalue(), "text/html")},
                    timeout=120.0,
                )
                if resp is not None:
                    if resp.status_code == 200:
                        active_result = resp.json()
                    else:
                        _show_api_error(resp)

    if active_result is None and selected_run_id is not None:
        resp = _safe_request(
            "GET",
            f"{api_base}/api/v1/runs/{selected_run_id}",
            headers=_headers(api_key),
            timeout=20.0,
        )
        if resp is not None and resp.status_code == 200:
            active_result = resp.json()

    if active_result is not None:
        st.divider()
        _render_run(api_base, api_key, active_result)


if __name__ == "__main__":
    main()

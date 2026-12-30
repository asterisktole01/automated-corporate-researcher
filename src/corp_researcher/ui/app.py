"""Streamlit analyst dashboard for AI Corporate Researcher.

Communicates strictly with the FastAPI backend (zero direct LLM SDK or raw SQL calls).
"""

from __future__ import annotations

import httpx
import streamlit as st

from corp_researcher.config import get_settings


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


def _render_run(api_base: str, api_key: str, run_payload: dict[str, object]) -> None:
    filing = run_payload["filing"]
    audit = run_payload["audit"]
    rows = run_payload["rows"]
    assert isinstance(filing, dict) and isinstance(audit, dict) and isinstance(rows, list)

    st.subheader(f"{filing['ticker']} — {filing['company_name']} ({filing['form_type']})")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Filing Date", str(filing["filing_date"]))
    col2.metric("LLM Provider", str(audit["provider"]))
    col3.metric("Fallback Used", "Yes" if audit["fallback_used"] else "No")
    col4.metric("iXBRL Reconciled", str(audit["ixbrl_reconciled"]))

    run_id = str(audit["run_id"])
    export_resp = _safe_request(
        "GET",
        f"{api_base}/api/v1/runs/{run_id}/export.xlsx",
        headers=_headers(api_key),
        timeout=30.0,
    )
    if export_resp is not None and export_resp.status_code == 200:
        filename = f"{filing['ticker']}_{str(filing['filing_date'])[:4]}_comp.xlsx"
        st.download_button(
            label="Download Excel Workbook (.xlsx)",
            data=export_resp.content,
            file_name=filename,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
        )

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
            st.dataframe(filtered, use_container_width=True)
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
            with st.expander(
                f"{r.get('executive_name')} ({r.get('fiscal_year')}) — {r.get('status')}"
            ):
                st.write("**Flag Reasons:**", r.get("flag_reasons") or "None")
                for fn in r.get("footnotes") or []:
                    st.markdown(
                        f"- **({fn.get('marker')}) [{fn.get('category')}]**: {fn.get('summary')}\n"
                        f"  > *{fn.get('verbatim_quote')}*"
                    )

    with tab_audit:
        st.json({"filing": filing, "audit": audit})


def main() -> None:
    st.set_page_config(page_title="AI Corporate Researcher", layout="wide")
    st.title("AI Corporate Researcher — DEF 14A Compensation Analyzer")
    st.caption("Public SEC EDGAR filings • Deterministic Verification • Audit-Ready Excel Export")

    settings = get_settings()
    with st.sidebar:
        st.header("Settings")
        api_base = st.text_input("FastAPI Base URL", value=settings.api_base_url)
        api_key = st.text_input("Access Key (optional)", type="password")
        st.divider()
        st.subheader("Recent Runs")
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

    tab_ticker, tab_url, tab_upload = st.tabs(
        ["Analyze by Ticker", "Analyze by SEC URL", "Upload Public HTML"]
    )
    active_result: dict[str, object] | None = None

    with tab_ticker:
        ticker = st.text_input("Stock Ticker (e.g., AAPL, MSFT)", value="AAPL")
        proxy_year = st.number_input(
            "Proxy Year (0 = latest)", min_value=0, max_value=2030, value=0
        )
        force_refresh = st.checkbox("Force refresh (bypass cache)", value=False)
        if st.button("Analyze Ticker", type="primary"):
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
                            st.error(f"Error {resp.status_code}: {resp.text}")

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
                            st.error(f"Error {resp.status_code}: {resp.text}")

    with tab_upload:
        uploaded = st.file_uploader("Upload public DEF 14A HTML file", type=["html", "htm"])
        upload_ticker = st.text_input("Label / Ticker", value="UPLOAD")
        if uploaded is not None and st.button("Analyze Uploaded HTML"):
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
                        st.error(f"Error {resp.status_code}: {resp.text}")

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

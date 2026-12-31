#!/bin/sh
set -eu

UI_PORT="${PORT:-8501}"

echo "Starting FastAPI backend on 127.0.0.1:8000..."
uvicorn corp_researcher.api.app:app --host 127.0.0.1 --port 8000 &
API_PID=$!

trap 'kill "$API_PID" 2>/dev/null || true' EXIT INT TERM

for i in $(seq 1 45); do
    if ! kill -0 "$API_PID" 2>/dev/null; then
        echo "WARNING: FastAPI process exited early during startup; Streamlit will attempt in-process recovery."
        break
    fi
    if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')" >/dev/null 2>&1; then
        echo "FastAPI backend is ready."
        break
    fi
    sleep 1
done

echo "Starting Streamlit UI on 0.0.0.0:${UI_PORT}..."
exec streamlit run src/corp_researcher/ui/app.py \
    --server.address=0.0.0.0 \
    --server.port="${UI_PORT}" \
    --server.headless=true

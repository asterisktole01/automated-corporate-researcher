#!/bin/sh
set -eu

# Render injects $PORT (defaults to 8501 for local/Docker Compose)
UI_PORT="${PORT:-8501}"

echo "Starting FastAPI backend on 127.0.0.1:8000..."
uvicorn corp_researcher.api.app:app --host 127.0.0.1 --port 8000 &
API_PID=$!

# Cleanly stop FastAPI if Streamlit exits
trap 'kill "$API_PID" 2>/dev/null || true' EXIT INT TERM

# Wait briefly for FastAPI to begin listening
for i in $(seq 1 30); do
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

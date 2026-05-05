#!/usr/bin/env bash
set -e

ROOT="$(cd "$(dirname "$0")" && pwd)"
VENV="$ROOT/.venv/bin"
ENV_FILE="$ROOT/.env"
LOG_DIR="$ROOT/logs"

mkdir -p "$LOG_DIR"

# ── Load environment variables ───────────────────────────────────────────────
if [ ! -f "$ENV_FILE" ]; then
  echo "ERROR: .env not found. Copy .env.example → .env and fill in your keys."
  exit 1
fi
set -a && source "$ENV_FILE" && set +a

# ── Kill any leftover processes ──────────────────────────────────────────────
pkill -f "uvicorn app.main" 2>/dev/null || true
pkill -f "streamlit run"   2>/dev/null || true
sleep 1

# ── Start FastAPI backend ────────────────────────────────────────────────────
echo ""
echo "▶  Starting FastAPI backend on http://localhost:8000 ..."
PYTHONPATH="$ROOT/backend" \
  "$VENV/uvicorn" app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --log-level info \
  > "$LOG_DIR/backend.log" 2>&1 &
BACKEND_PID=$!
echo "   PID $BACKEND_PID  •  logs → logs/backend.log"

# ── Wait for backend to be ready ────────────────────────────────────────────
echo -n "   Waiting for backend"
for i in $(seq 1 20); do
  if curl -sf http://localhost:8000/health > /dev/null 2>&1; then
    echo " ✓"
    break
  fi
  echo -n "."
  sleep 1
done

# ── Start Streamlit frontend ─────────────────────────────────────────────────
echo ""
echo "▶  Starting Streamlit UI on http://localhost:8501 ..."
BACKEND_URL=http://localhost:8000 \
  "$VENV/streamlit" run "$ROOT/frontend/app.py" \
    --server.port 8501 \
    --server.headless true \
    --browser.gatherUsageStats false \
  > "$LOG_DIR/frontend.log" 2>&1 &
FRONTEND_PID=$!
echo "   PID $FRONTEND_PID  •  logs → logs/frontend.log"

# ── Wait for frontend to be ready ───────────────────────────────────────────
echo -n "   Waiting for frontend"
for i in $(seq 1 20); do
  if curl -sf http://localhost:8501/_stcore/health > /dev/null 2>&1; then
    echo " ✓"
    break
  fi
  echo -n "."
  sleep 1
done

# ── Summary ──────────────────────────────────────────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  Market Size Estimator is running"
echo ""
echo "  UI         →  http://localhost:8501"
echo "  API        →  http://localhost:8000"
echo "  API Docs   →  http://localhost:8000/docs"
echo ""
echo "  Logs       →  logs/backend.log  |  logs/frontend.log"
echo "  To stop    →  ./stop.sh"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# Save PIDs for stop.sh
echo "$BACKEND_PID"  > "$LOG_DIR/backend.pid"
echo "$FRONTEND_PID" > "$LOG_DIR/frontend.pid"

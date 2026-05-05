#!/usr/bin/env bash
ROOT="$(cd "$(dirname "$0")" && pwd)"
LOG_DIR="$ROOT/logs"

echo "Stopping Market Size Estimator..."

# Kill by saved PIDs first, then by process name as fallback
for svc in backend frontend; do
  PID_FILE="$LOG_DIR/$svc.pid"
  if [ -f "$PID_FILE" ]; then
    PID=$(cat "$PID_FILE")
    kill "$PID" 2>/dev/null && echo "  stopped $svc (PID $PID)" || true
    rm -f "$PID_FILE"
  fi
done

pkill -f "uvicorn app.main" 2>/dev/null || true
pkill -f "streamlit run"   2>/dev/null || true

echo "Done."

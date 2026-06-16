#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

echo "[run.sh] project root: $ROOT"

# --- Backend setup ---
echo "[run.sh] setting up backend venv..."
if [ ! -d "$ROOT/.venv" ]; then
  python3 -m venv "$ROOT/.venv"
fi
# shellcheck disable=SC1091
source "$ROOT/.venv/bin/activate"

echo "[run.sh] installing backend requirements..."
pip install --quiet --upgrade pip
pip install --quiet -r "$ROOT/backend/requirements.txt"

echo "[run.sh] starting backend..."
cd "$ROOT/backend"
python3 main.py &
BACKEND_PID=$!
cd "$ROOT"
echo "[run.sh] backend PID: $BACKEND_PID"

# --- Frontend setup ---
if [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "[run.sh] installing frontend dependencies..."
  (cd "$ROOT/frontend" && npm install)
fi

echo "[run.sh] starting frontend..."
cd "$ROOT/frontend"
if npm run | grep -qE '^  dev$'; then
  npm run dev &
else
  npm start &
fi
FRONTEND_PID=$!
cd "$ROOT"
echo "[run.sh] frontend PID: $FRONTEND_PID"

trap 'echo "[run.sh] shutting down..."; kill $BACKEND_PID $FRONTEND_PID 2>/dev/null || true' INT TERM EXIT

wait

#!/usr/bin/env bash
# Sets up and starts both halves of IdeaGraph. Ctrl+C stops them.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d backend/.venv ]; then
  python3 -m venv backend/.venv 2>/dev/null || python -m venv backend/.venv
fi
PY="$PWD/backend/.venv/bin/python"
[ -x "$PY" ] || PY="$PWD/backend/.venv/Scripts/python.exe" # Windows

"$PY" -m pip install --quiet -r backend/requirements-dev.txt
[ -d frontend/node_modules ] || (cd frontend && npm install)

trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
(cd backend && exec "$PY" -m uvicorn main:app --port 8000) &
(cd frontend && exec npm run dev) &
wait

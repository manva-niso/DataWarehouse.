#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "=== Job Market Pulse (Standalone Mode) ==="

if command -v uv >/dev/null 2>&1; then
  echo "[1/2] Syncing environment with uv..."
  uv sync --no-dev
  echo "[2/2] Bootstrapping warehouse & launching http://127.0.0.1:8501..."
  exec uv run job-market-pulse "$@"
else
  if [ ! -d ".venv" ]; then
    echo "[1/3] Creating Python virtual environment (.venv)..."
    python3 -m venv .venv
  fi
  echo "[2/3] Installing dependencies..."
  ./.venv/bin/python -m pip install -q --upgrade pip
  ./.venv/bin/python -m pip install -q -e .
  echo "[3/3] Bootstrapping warehouse & launching http://127.0.0.1:8501..."
  exec ./.venv/bin/job-market-pulse "$@"
fi

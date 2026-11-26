#!/usr/bin/env bash
# Starts Ledgerline locally on Linux/macOS without Docker.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ ! -f "$ROOT_DIR/.env" ]]; then
  cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
fi

if [[ ! -f "$ROOT_DIR/frontend/dist/index.html" ]]; then
  echo "Building React frontend..."
  (cd "$ROOT_DIR/frontend" && npm install && npm run build)
fi

echo "Applying PostgreSQL migrations..."
(cd "$ROOT_DIR/backend" && python app/jobs/migrate.py)

if command -v mailpit >/dev/null 2>&1; then
  if ! pgrep -x mailpit >/dev/null 2>&1; then
    mailpit --smtp 127.0.0.1:1025 --listen 127.0.0.1:8025 >/dev/null 2>&1 &
  fi
fi

echo "Starting Ledgerline at http://127.0.0.1:8000"
cd "$ROOT_DIR/backend"
exec uvicorn app.main:app --host 127.0.0.1 --port 8000

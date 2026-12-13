#!/usr/bin/env bash
# start_backend.sh — Pasaley FastAPI backend
# Usage: ./start_backend.sh [--port 8000]

set -e
cd "$(dirname "$0")"

PORT="8000"
if [ "${1:-}" = "--port" ] && [ -n "${2:-}" ]; then
  PORT="$2"
elif [ -n "${1:-}" ]; then
  PORT="$1"
fi

echo "🚀 Starting Pasaley backend on port $PORT"

# Create virtualenv if missing
if [ ! -d ".venv" ]; then
  echo "📦 Creating virtual environment..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip -q
  .venv/bin/pip install -r backend/requirements.txt -q
  echo "✅ Dependencies installed"
fi

# Run Alembic migrations only when MIGRATION_DATABASE_URL is configured
if PYTHONPATH=backend .venv/bin/python -c "from app.config import get_settings; url = get_settings().migration_database_url or ''; exit(0 if url and 'YOUR_' not in url else 1)"; then
  cd backend
  ../.venv/bin/alembic upgrade head
  cd ..
else
  echo "ℹ️  Using SQLite dev fallback (tables auto-create on startup)"
fi

echo ""
echo "  API docs:     http://localhost:$PORT/docs"
echo "  OpenAPI JSON: http://localhost:$PORT/openapi.json"
echo "  Health check: http://localhost:$PORT/health"
echo ""

.venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port "$PORT" --reload

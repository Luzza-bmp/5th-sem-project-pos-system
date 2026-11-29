#!/usr/bin/env bash
# start_backend.sh — Pasaley FastAPI backend
# Usage: ./start_backend.sh [--port 8000]

set -e
cd "$(dirname "$0")"

PORT="${1:-8000}"
ENV_FILE=".env"

echo "🚀 Starting Pasaley backend on port $PORT"

# Create .env from example if it doesn't exist
if [ ! -f "$ENV_FILE" ]; then
  cp .env.example "$ENV_FILE"
  echo "✅ Created .env from .env.example (using SQLite dev fallback)"
fi

# Create virtualenv if missing
if [ ! -d ".venv" ]; then
  echo "📦 Creating virtual environment..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip -q
  .venv/bin/pip install -r backend/requirements.txt -q
  echo "✅ Dependencies installed"
fi

# Run Alembic migrations (auto-applies for SQLite)
cd backend
../.venv/bin/alembic upgrade head
cd ..

echo ""
echo "  API docs:     http://localhost:$PORT/docs"
echo "  OpenAPI JSON: http://localhost:$PORT/openapi.json"
echo "  Health check: http://localhost:$PORT/health"
echo ""

.venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port "$PORT" --reload

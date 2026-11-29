#!/usr/bin/env bash
# start_frontend.sh — Pasaley React/Vite frontend
# Starts on http://localhost:5173 and proxies /api → http://localhost:8000

set -e
cd "$(dirname "$0")/frontend"

if [ ! -d "node_modules" ]; then
  echo "📦 Installing npm dependencies..."
  npm install
fi

echo ""
echo "  Frontend URL: http://localhost:5173"
echo "  API proxy:    http://localhost:5173/api → http://localhost:8000"
echo ""

npm run dev

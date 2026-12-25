# start_backend.ps1 - Pasaley FastAPI backend
# Usage: .\start_backend.ps1 [-Port 8000]

param(
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "Starting Pasaley backend on port $Port"

# Create virtualenv if missing
if (-not (Test-Path ".venv")) {
    Write-Host "Creating virtual environment..."
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    if ($pyCmd) {
        & py -3 -m venv .venv
    } else {
        & python -m venv .venv
    }
    & .\.venv\Scripts\python.exe -m pip install --upgrade pip -q
    & .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt -q
    Write-Host "Dependencies installed"
}

# Run Alembic migrations only when MIGRATION_DATABASE_URL is configured
$env:PYTHONPATH = "backend"
& .\.venv\Scripts\python.exe -c "from app.config import get_settings; url = get_settings().migration_database_url or ''; raise SystemExit(0 if url and 'YOUR_' not in url else 1)"
if ($LASTEXITCODE -eq 0) {
    Push-Location backend
    try {
        & ..\.venv\Scripts\alembic.exe upgrade head
    } finally {
        Pop-Location
    }
} else {
    Write-Host "Using SQLite dev fallback (tables auto-create on startup)"
}

Write-Host ""
Write-Host "  API docs:     http://localhost:$Port/docs"
Write-Host "  OpenAPI JSON: http://localhost:$Port/openapi.json"
Write-Host "  Health check: http://localhost:$Port/health"
Write-Host ""

& .\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 0.0.0.0 --port $Port --reload

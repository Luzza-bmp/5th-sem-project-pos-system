# start_frontend.ps1 - Pasaley React/Vite frontend
# Starts on http://localhost:5173 and proxies /api -> http://localhost:8000

$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "frontend")

if (-not (Test-Path "node_modules")) {
    Write-Host "Installing npm dependencies..."
    npm install
}

Write-Host ""
Write-Host "  Frontend URL: http://localhost:5173"
Write-Host "  API proxy:    http://localhost:5173/api -> http://localhost:8000"
Write-Host ""

npm run dev

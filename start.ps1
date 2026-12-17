# Job Market Pulse — One-Click Windows Launcher
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "=== Job Market Pulse (Standalone Mode) ===" -ForegroundColor Cyan

if (Get-Command uv -ErrorAction SilentlyContinue) {
    Write-Host "[1/3] Syncing environment with uv..." -ForegroundColor Green
    uv sync --no-dev
    Write-Host "[2/3] Bootstrapping local DuckDB warehouse & launching app..." -ForegroundColor Green
    Write-Host "[3/3] Opening http://127.0.0.1:8501 (Ctrl+C to stop)" -ForegroundColor Yellow
    uv run job-market-pulse @args
} else {
    if (-not (Test-Path ".venv")) {
        Write-Host "[1/3] Creating Python virtual environment (.venv)..." -ForegroundColor Green
        python -m venv .venv
    }
    Write-Host "[2/3] Installing package dependencies..." -ForegroundColor Green
    & ".\.venv\Scripts\python.exe" -m pip install -q --upgrade pip
    & ".\.venv\Scripts\python.exe" -m pip install -q -e .
    Write-Host "[3/3] Launching Job Market Pulse at http://127.0.0.1:8501..." -ForegroundColor Yellow
    & ".\.venv\Scripts\job-market-pulse.exe" @args
}

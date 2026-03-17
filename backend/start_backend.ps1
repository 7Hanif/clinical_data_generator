# Backend Startup Script
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Starting SDTM Backend Server" -ForegroundColor Cyan
Write-Host "========================================`n" -ForegroundColor Cyan

# Check if virtual environment exists
if (-not (Test-Path "venv\Scripts\Activate.ps1")) {
    Write-Host "Creating virtual environment..." -ForegroundColor Yellow
    python -m venv venv
}

# Activate virtual environment
Write-Host "Activating virtual environment..." -ForegroundColor Yellow
& .\venv\Scripts\Activate.ps1

# Check if .env exists
if (-not (Test-Path ".env")) {
    Write-Host "`n⚠️  WARNING: .env file not found!" -ForegroundColor Yellow
    Write-Host "   Creating .env from .env.example..." -ForegroundColor Yellow
    if (Test-Path ".env.example") {
        Copy-Item .env.example .env
        Write-Host "   ✅ Created .env file" -ForegroundColor Green
        Write-Host "   ⚠️  Please edit .env and add your OpenAI API key!`n" -ForegroundColor Yellow
    }
}

# Install/verify dependencies
Write-Host "Checking dependencies..." -ForegroundColor Yellow
pip install -q -r requirements.txt --quiet 2>&1 | Out-Null
Write-Host "✅ Dependencies ready`n" -ForegroundColor Green

# Start server
Write-Host "Starting server on http://localhost:8000..." -ForegroundColor Cyan
Write-Host "Press Ctrl+C to stop`n" -ForegroundColor Yellow
Write-Host "========================================`n" -ForegroundColor Cyan

python start_server.py

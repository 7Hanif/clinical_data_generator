# Start Both Servers Script
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  SDTM Platform - Server Startup" -ForegroundColor Cyan
Write-Host "========================================`n" -ForegroundColor Cyan

Write-Host "This script will start both backend and frontend servers." -ForegroundColor White
Write-Host "You need TWO terminal windows - one for each server.`n" -ForegroundColor Yellow

Write-Host "TERMINAL 1 - Backend (Run this first):" -ForegroundColor Green
Write-Host "  cd backend" -ForegroundColor Gray
Write-Host "  .\start_backend.ps1`n" -ForegroundColor Gray

Write-Host "TERMINAL 2 - Frontend (Run after backend starts):" -ForegroundColor Green
Write-Host "  cd frontend" -ForegroundColor Gray
Write-Host "  npm start`n" -ForegroundColor Gray

Write-Host "Then access:" -ForegroundColor White
Write-Host "  Frontend: http://localhost:3000" -ForegroundColor Cyan
Write-Host "  Backend:  http://localhost:8000" -ForegroundColor Cyan
Write-Host "  API Docs: http://localhost:8000/docs`n" -ForegroundColor Cyan

Write-Host "Press any key to open backend startup instructions..." -ForegroundColor Yellow
$null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")

# Open backend terminal
Write-Host "`nOpening backend directory..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\backend'; .\start_backend.ps1"

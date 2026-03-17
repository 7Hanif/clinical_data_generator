# Kill Script for SDTM Platform
# This script stops all running backend and frontend servers

Write-Host "========================================" -ForegroundColor Red
Write-Host "SDTM Platform - Kill All Servers" -ForegroundColor Red
Write-Host "========================================" -ForegroundColor Red
Write-Host ""

$killedCount = 0

# Kill backend processes (port 8000)
Write-Host "Stopping backend server (port 8000)..." -ForegroundColor Yellow
$backendProcesses = Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique
if ($backendProcesses) {
    foreach ($processId in $backendProcesses) {
        try {
            $process = Get-Process -Id $processId -ErrorAction SilentlyContinue
            if ($process) {
                Write-Host "  Killing backend process (PID: $processId, Name: $($process.ProcessName))..." -ForegroundColor Yellow
                Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
                $killedCount++
            }
        } catch {
            Write-Host "  Could not kill process $processId" -ForegroundColor Red
        }
    }
} else {
    Write-Host "  No backend process found on port 8000" -ForegroundColor Gray
}

# Kill frontend processes (port 3000)
Write-Host "Stopping frontend server (port 3000)..." -ForegroundColor Yellow
$frontendProcesses = Get-NetTCPConnection -LocalPort 3000 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique
if ($frontendProcesses) {
    foreach ($processId in $frontendProcesses) {
        try {
            $process = Get-Process -Id $processId -ErrorAction SilentlyContinue
            if ($process) {
                Write-Host "  Killing frontend process (PID: $processId, Name: $($process.ProcessName))..." -ForegroundColor Yellow
                Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
                $killedCount++
            }
        } catch {
            Write-Host "  Could not kill process $processId" -ForegroundColor Red
        }
    }
} else {
    Write-Host "  No frontend process found on port 3000" -ForegroundColor Gray
}

# Kill any Python processes running start_server.py
Write-Host "Stopping Python start_server processes..." -ForegroundColor Yellow
$pythonProcesses = Get-Process python -ErrorAction SilentlyContinue | Where-Object {
    $_.Path -like "*sdtm-platform-complete*"
}
if ($pythonProcesses) {
    foreach ($proc in $pythonProcesses) {
        try {
            Write-Host "  Killing Python process (PID: $($proc.Id))..." -ForegroundColor Yellow
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
            $killedCount++
        } catch {
            Write-Host "  Could not kill Python process $($proc.Id)" -ForegroundColor Red
        }
    }
} else {
    Write-Host "  No Python start_server processes found" -ForegroundColor Gray
}

# Kill any Node processes
Write-Host "Stopping Node.js/npm processes..." -ForegroundColor Yellow
$nodeProcesses = Get-Process node -ErrorAction SilentlyContinue | Where-Object {
    $_.Path -like "*sdtm-platform-complete*"
}
if ($nodeProcesses) {
    foreach ($proc in $nodeProcesses) {
        try {
            Write-Host "  Killing Node process (PID: $($proc.Id))..." -ForegroundColor Yellow
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
            $killedCount++
        } catch {
            Write-Host "  Could not kill Node process $($proc.Id)" -ForegroundColor Red
        }
    }
} else {
    Write-Host "  No Node.js processes found" -ForegroundColor Gray
}

Write-Host ""
Write-Host "========================================" -ForegroundColor Red
if ($killedCount -gt 0) {
    Write-Host "Killed $killedCount process(es)" -ForegroundColor Green
} else {
    Write-Host "No processes found to kill" -ForegroundColor Yellow
}
Write-Host "========================================" -ForegroundColor Red
Write-Host ""

# Wait a moment for processes to fully terminate
Start-Sleep -Seconds 2

# Verify ports are free
Write-Host "Verifying ports are free..." -ForegroundColor Cyan
$port8000 = Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue
$port3000 = Get-NetTCPConnection -LocalPort 3000 -ErrorAction SilentlyContinue

if (-not $port8000) {
    Write-Host "Port 8000 is free" -ForegroundColor Green
} else {
    Write-Host "Port 8000 is still in use" -ForegroundColor Yellow
}

if (-not $port3000) {
    Write-Host "Port 3000 is free" -ForegroundColor Green
} else {
    Write-Host "Port 3000 is still in use" -ForegroundColor Yellow
}

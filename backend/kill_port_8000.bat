@echo off
REM Kill any process using port 8000 (backend server). Run from backend folder or project root.
echo Checking for process on port 8000...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :8000 ^| findstr LISTENING') do (
  echo Killing PID %%a ...
  taskkill /PID %%a /F
)
if errorlevel 1 (
  echo No process found listening on port 8000.
) else (
  echo Done.
)
pause

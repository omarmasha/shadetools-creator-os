@echo off
setlocal
cd /d "%~dp0"
title ShadeTools Creator OS - One-Time Setup

if not exist ".venv\Scripts\python.exe" (
  echo [1/5] Creating the private Python environment...
  py -m venv .venv
  if errorlevel 1 goto :error
) else (
  echo [1/5] Existing Python environment found.
)

echo [2/5] Removing the old browser interface and migrating existing private data...
".venv\Scripts\python.exe" cleanup_legacy_interface.py
".venv\Scripts\python.exe" migrate_existing.py

echo [3/5] Updating required packages...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :error
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :error

echo [4/5] Running local verification tests...
".venv\Scripts\python.exe" self_test.py
if errorlevel 1 goto :error

echo [5/5] Creating the ShadeTools desktop shortcut...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0create_shortcut.ps1"
if errorlevel 1 goto :error

echo.
echo Setup completed. Opening ShadeTools Creator OS...
start "" ".venv\Scripts\pythonw.exe" "%~dp0desktop_app.py"
exit /b 0

:error
echo.
echo Setup did not finish. Read the error above.
pause
exit /b 1

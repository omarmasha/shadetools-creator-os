@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  start "" "%~dp0INSTALL_OR_UPDATE.bat"
  exit /b
)
start "" ".venv\Scripts\pythonw.exe" "%~dp0desktop_app.py"
exit /b

@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing. Follow the guide to create .venv first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pump_agent.gui
if errorlevel 1 pause

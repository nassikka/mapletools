@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m maple_tools.xp_tracker %*
if errorlevel 1 pause

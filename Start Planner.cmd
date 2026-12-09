@echo off
cd /d "%~dp0"
python -B run_planner.py %*
if errorlevel 1 pause

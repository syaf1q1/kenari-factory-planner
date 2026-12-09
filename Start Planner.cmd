@echo off
cd /d "%~dp0"
rem Use the project's .venv when it exists, otherwise the Python on PATH.
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -B run_planner.py %*
if errorlevel 1 pause

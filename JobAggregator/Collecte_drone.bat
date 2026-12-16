@echo off
setlocal
cd /d "%~dp0"
title GalliJobs Search - collecte drone
if not exist "logs" mkdir "logs"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"
"%PYTHON%" main.py --profile drone %* >> "logs\collecte_drone.log" 2>&1

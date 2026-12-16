@echo off
setlocal
cd /d "%~dp0"
title GalliJobs Search - collecte archviz
if not exist "logs" mkdir "logs"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"
"%PYTHON%" main.py --profile archviz %* >> "logs\collecte_archviz.log" 2>&1

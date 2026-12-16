@echo off
setlocal
cd /d "%~dp0"
title GalliJobs Search - collecte jeu-video
if not exist "logs" mkdir "logs"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"
"%PYTHON%" main.py --profile jeu-video %* >> "logs\collecte_jeu-video.log" 2>&1

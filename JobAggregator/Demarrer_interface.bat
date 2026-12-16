@echo off
setlocal
cd /d "%~dp0"
title GalliJobs Search - interface

rem Si l'interface tourne deja, on ouvre simplement la page dans le navigateur.
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) { exit 1 } else { exit 0 }"
if errorlevel 1 (
    start "" http://127.0.0.1:8000/
    exit /b 0
)

rem Priorite au venv installe par GalliJobs_Search_INSTALL, sinon Python du PATH.
set "PYTHONW=%~dp0.venv\Scripts\pythonw.exe"
if exist "%PYTHONW%" goto :start

set "PYTHONW=pythonw"
where pythonw >nul 2>&1
if errorlevel 1 (
    echo.
    echo pythonw est introuvable dans le PATH.
    echo Lancez d'abord GalliJobs_Search_INSTALL, ou ouvrez un terminal dans ce dossier
    echo et lancez : python tray_app.py
    echo.
    pause
    exit /b 1
)

:start
start "" "%PYTHONW%" tray_app.py
exit /b 0

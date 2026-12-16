@echo off
setlocal
cd /d "%~dp0"
title GalliJobs Search - Reglages

rem Priorite au venv installe par GalliJobs_Search_INSTALL, sinon Python du PATH.
set "PYTHON=%~dp0.venv\Scripts\python.exe"
if exist "%PYTHON%" goto :check_port
set "PYTHON=python"
where python >nul 2>&1
if errorlevel 1 (
    echo.
    echo Python est introuvable dans le PATH.
    echo Lancez d'abord GalliJobs_Search_INSTALL, ou ouvrez un terminal dans ce dossier
    echo et lancez : python webapp.py
    echo.
    pause
    exit /b 1
)

:check_port

rem Si aucun argument n'est fourni, on utilise le port 8000 : vérifie qu'il est libre.
if "%~1"=="" (
    powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) { exit 1 } else { exit 0 }"
    if errorlevel 1 (
        echo.
        echo Un serveur GalliJobs Search tourne deja sur le port 8000.
        echo.
        choice /C ON /N /M "Voulez-vous l'arreter et relancer le serveur ? [O=oui, N=non] "
        if errorlevel 2 (
            echo.
            echo Serveur conserve. Ouvrez http://127.0.0.1:8000 dans le navigateur.
            echo.
            pause
            exit /b 0
        )
        powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Arreter_serveur.ps1" -Port 8000 -Restart
        if errorlevel 3 (
            echo.
            echo L'interface a ete relancee dans la barre des taches.
            timeout /t 3 >nul
            exit /b 0
        )
        if errorlevel 1 (
            echo.
            echo Impossible d'arreter le serveur du port 8000.
            echo Redemarrez le PC ou lancez : python webapp.py --port 9000
            echo.
            pause
            exit /b 1
        )
    )
)

echo ============================================
echo  GalliJobs Search - interface de reglages
echo ============================================
echo.
echo Laisse cette fenetre ouverte pendant l'utilisation.
echo Le navigateur va s'ouvrir sur http://127.0.0.1:8000
echo Pour arreter : Ctrl+C ou fermer cette fenetre.
echo.
"%PYTHON%" webapp.py %*

echo.
echo L'interface est arretee.
pause

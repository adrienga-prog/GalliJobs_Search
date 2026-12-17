@echo off
setlocal
chcp 65001 >nul
set "HERE=%~dp0"
cd /d "%TEMP%"
title GalliJobs Search - desinstallation

rem Le script PowerShell vit dans installer/ ; une installation existante le
rem garde a la racine, a cote de ce .bat.
set "PS1=%HERE%installer\GalliJobs_Search_UNINSTALL.ps1"
if not exist "%PS1%" set "PS1=%HERE%GalliJobs_Search_UNINSTALL.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "%PS1%" -NoPause %*
set "CODE=%ERRORLEVEL%"

echo.
if "%CODE%"=="0" (
    echo Termine.
) else (
    echo Echec de la desinstallation ^(code %CODE%^).
)
echo.
pause
exit /b %CODE%

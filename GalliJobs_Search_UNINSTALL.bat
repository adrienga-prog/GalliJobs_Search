@echo off
setlocal
chcp 65001 >nul
set "HERE=%~dp0"
cd /d "%TEMP%"
title GalliJobs Search - desinstallation

powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%GalliJobs_Search_UNINSTALL.ps1" -NoPause %*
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

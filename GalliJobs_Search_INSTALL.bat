@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title GalliJobs Search - installation

set "NOPAUSE="
echo %* | findstr /I /C:"-Silent" >nul
if not errorlevel 1 set "NOPAUSE=1"
echo %* | findstr /I /C:"-NoPause" >nul
if not errorlevel 1 set "NOPAUSE=1"

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0GalliJobs_Search_INSTALL.ps1" %*
set "CODE=%ERRORLEVEL%"

echo.
if "%CODE%"=="0" (
    echo Termine.
) else (
    echo Echec de l'operation ^(code %CODE%^).
)
echo.
if not defined NOPAUSE pause
exit /b %CODE%

@echo off
rem docmd launcher for Windows: double-click to stop docmd.
rem Must keep CRLF line endings and ASCII text only.
setlocal EnableExtensions
cd /d "%~dp0\.."
title docmd

set "ENGINE="
where docker >nul 2>&1 && set "ENGINE=docker"
if not defined ENGINE where podman >nul 2>&1 && set "ENGINE=podman"
if not defined ENGINE goto :not_running

"%ENGINE%" info >nul 2>&1
if errorlevel 1 goto :not_running

%ENGINE% compose down
if errorlevel 1 goto :stop_failed
echo.
echo docmd has stopped. You can close this window.
ping -n 4 127.0.0.1 >nul
exit /b 0

:not_running
echo docmd is not running.
ping -n 4 127.0.0.1 >nul
exit /b 0

:stop_failed
echo.
echo docmd could not be stopped. The messages above say why.
pause
exit /b 1

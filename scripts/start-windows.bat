@echo off
rem docmd launcher for Windows: double-click to start docmd and open it in the browser.
rem
rem Steps: find Docker (starting Docker Desktop if needed), create .env if missing,
rem get the docmd image (download it when .env names a registry, else load the bundled .tar
rem file, else build it from source), start the
rem container, wait until it answers, then open the browser.
rem
rem Plain batch on purpose: no PowerShell, so execution policies on managed laptops do
rem not get in the way. This file must keep CRLF line endings and ASCII text only.
rem Set DOCMD_NO_BROWSER=1 to skip opening the browser.
setlocal EnableExtensions
cd /d "%~dp0\.."
title docmd

rem ---- 1. Container runtime ----
set "ENGINE="
where docker >nul 2>&1 && set "ENGINE=docker"
if not defined ENGINE where podman >nul 2>&1 && set "ENGINE=podman"
if not defined ENGINE goto :no_runtime
set "COMPOSE=%ENGINE% compose"

"%ENGINE%" info >nul 2>&1
if not errorlevel 1 goto :runtime_ok
if /i not "%ENGINE%"=="docker" goto :runtime_down
set "DESKTOP=%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
if not exist "%DESKTOP%" goto :runtime_down
echo Starting Docker Desktop. This can take a minute or two...
start "" "%DESKTOP%"
set /a TRIES=0
:wait_runtime
"%ENGINE%" info >nul 2>&1
if not errorlevel 1 goto :runtime_ok
set /a TRIES+=1
if %TRIES% GEQ 60 goto :runtime_down
ping -n 3 127.0.0.1 >nul
goto :wait_runtime
:runtime_ok

rem ---- 2. Settings ----
if exist ".env" goto :env_ready
if not exist ".env.example" goto :env_ready
copy ".env.example" ".env" >nul
:env_ready
set "PORT=8080"
set "VARIANT=lite"
set "REPO="
set "TAG="
if exist ".env" for /f "usebackq tokens=1,* delims==" %%A in (".env") do call :read_setting "%%A" "%%B"

rem Already running: just open the browser.
set "RUNNING="
for /f %%I in ('%COMPOSE% ps --status running -q 2^>nul') do set "RUNNING=%%I"
if defined RUNNING (
  echo docmd is already running.
  goto :open_browser
)

rem ---- 3. Image ----
if defined REPO goto :registry_image
"%ENGINE%" image inspect "docmd:%VARIANT%" >nul 2>&1
if not errorlevel 1 goto :image_ready
set "TAR="
for %%F in ("docmd-%VARIANT%-*.tar") do if not defined TAR set "TAR=%%~fF"
if defined TAR goto :load_image
if exist "Dockerfile" goto :build_image
goto :no_image

:registry_image
if not defined TAG set "TAG=%VARIANT%"
"%ENGINE%" image inspect "%REPO%:%TAG%" >nul 2>&1
if not errorlevel 1 goto :image_ready
echo Downloading docmd (%REPO%:%TAG%). This happens once and can take a few minutes...
%COMPOSE% pull
if errorlevel 1 goto :pull_failed
goto :image_ready

:load_image
echo Loading docmd. This happens once and can take a minute...
"%ENGINE%" load -i "%TAR%"
if errorlevel 1 goto :load_failed
goto :image_ready

:build_image
echo Building docmd from source. This can take several minutes...
%COMPOSE% build
if errorlevel 1 goto :build_failed
:image_ready

rem ---- 4. Start ----
echo Starting docmd...
%COMPOSE% up -d --no-build
if errorlevel 1 goto :start_failed

where curl.exe >nul 2>&1
if errorlevel 1 goto :no_curl
echo Waiting for docmd to be ready...
set /a TRIES=0
:wait_health
curl.exe -sf -o nul "http://127.0.0.1:%PORT%/healthz" >nul 2>&1
if not errorlevel 1 goto :open_browser
set /a TRIES+=1
if %TRIES% GEQ 60 goto :not_healthy
ping -n 2 127.0.0.1 >nul
goto :wait_health

:no_curl
rem Very old Windows without curl.exe: give the container a moment, then open the page.
ping -n 11 127.0.0.1 >nul

:open_browser
echo.
echo docmd is running at http://localhost:%PORT%
if not defined DOCMD_NO_BROWSER start "" "http://localhost:%PORT%"
echo You can close this window. To stop docmd, double-click Stop docmd.
ping -n 6 127.0.0.1 >nul
exit /b 0

rem ---- Reads one NAME=value pair from .env ----
:read_setting
rem An empty value leaves the loop variable undefined, which arrives as literal text
rem starting with a percent sign. Ignore those.
set "VAL=%~2"
if not defined VAL goto :eof
if "%VAL:~0,1%"=="%%" goto :eof
if /i "%~1"=="DOCMD_PORT" set "PORT=%VAL%"
if /i "%~1"=="DOCMD_VARIANT" set "VARIANT=%VAL%"
if /i "%~1"=="DOCMD_IMAGE_REPO" set "REPO=%VAL%"
if /i "%~1"=="DOCMD_IMAGE_TAG" set "TAG=%VAL%"
goto :eof

rem ---- Problems: say what is wrong in plain words, then wait for a key ----
:no_runtime
echo.
echo docmd needs Docker Desktop, and it is not installed.
echo Install it from https://www.docker.com/products/docker-desktop and open it once,
echo then double-click this file again.
goto :fail

:runtime_down
echo.
echo Docker is not running.
echo Open Docker Desktop, wait until it says the engine is running,
echo then double-click this file again.
goto :fail

:no_image
echo.
echo The docmd image file is missing. It is named docmd-%VARIANT%-something.tar
echo Unzip the whole bundle and keep its files together,
echo then double-click this file again.
goto :fail

:load_failed
echo.
echo The docmd image file could not be loaded. Try downloading the bundle again.
goto :fail

:pull_failed
echo.
echo docmd could not be downloaded. Check that this computer is online,
echo then double-click this file again. The messages above say more.
goto :fail

:build_failed
echo.
echo docmd could not be built. The messages above say why.
goto :fail

:start_failed
echo.
echo docmd could not start. If the messages above mention a port, another program
echo is using it. Open the file named .env in Notepad, change DOCMD_PORT to another
echo number such as 8081, and double-click this file again.
goto :fail

:not_healthy
echo.
echo docmd started but is not answering on port %PORT%.
echo To see why, open a Command Prompt in this folder and run: %COMPOSE% logs
goto :fail

:fail
echo.
pause
exit /b 1

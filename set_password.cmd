@echo off
rem set_password.cmd - Store PDF passwords in Windows Credential Manager
rem Passwords are always entered interactively; command-line passwords are rejected.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Cannot find .venv\Scripts\python.exe. Please run setup_env.cmd first.
    pause
    exit /b 1
)

set "SAFE_ARG="
if /I "%~1"=="--show"    set "SAFE_ARG=--show"
if /I "%~1"=="--clear"   set "SAFE_ARG=--clear"
if /I "%~1"=="--replace" set "SAFE_ARG=--replace"

if not "%~1"=="" if not defined SAFE_ARG (
    echo [WARN] Passwords are not accepted on the command line.
    echo        Please type them at the interactive prompt instead.
)

".venv\Scripts\python.exe" set_password.py %SAFE_ARG%
echo.
pause

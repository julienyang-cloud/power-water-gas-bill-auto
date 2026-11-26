@echo off
rem set_password.cmd - Store PDF passwords in Windows Credential Manager
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Cannot find .venv\Scripts\python.exe. Please run setup_env.cmd first.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" set_password.py %*
echo.
pause

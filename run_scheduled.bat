@echo off
rem run_scheduled.bat - Windows Scheduled Task entrypoint (Pure ASCII)
setlocal
cd /d "%~dp0"

if not exist "logs" mkdir "logs"

set "LOGFILE=logs\scheduled_run.log"

echo ====================================================== >> "%LOGFILE%"
echo [%date% %time%] Bill automation scheduled run started >> "%LOGFILE%"
echo ====================================================== >> "%LOGFILE%"

if not exist ".venv\Scripts\python.exe" (
    echo [%date% %time%] [ERROR] Missing .venv\Scripts\python.exe. Please run setup_env.cmd. >> "%LOGFILE%"
    exit /b 1
)

".venv\Scripts\python.exe" main.py --scheduled >> "%LOGFILE%" 2>&1
set "RC=%ERRORLEVEL%"

echo. >> "%LOGFILE%"
echo [%date% %time%] Finished with exit code: %RC% >> "%LOGFILE%"
echo ====================================================== >> "%LOGFILE%"
echo. >> "%LOGFILE%"

exit /b %RC%

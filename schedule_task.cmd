@echo off
rem schedule_task.cmd - Windows Scheduled Task Manager wrapper (Pure ASCII)
setlocal
cd /d "%~dp0"

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0schedule_task.ps1" %*
set "RC=%ERRORLEVEL%"

echo.
pause
exit /b %RC%

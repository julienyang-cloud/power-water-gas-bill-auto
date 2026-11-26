@echo off
rem setup_env.cmd - wrapper that bypasses PowerShell execution policy
rem Double-click this file, or run it from cmd / PowerShell.

setlocal
cd /d "%~dp0"

echo ============================================
echo  Bill automation - environment setup
echo ============================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_env.ps1"
set "RC=%ERRORLEVEL%"

echo.
if not "%RC%"=="0" (
    echo Setup FAILED with exit code %RC%.
    echo Check the messages above, then run this file again.
) else (
    echo Setup finished.
)
echo.
pause
exit /b %RC%

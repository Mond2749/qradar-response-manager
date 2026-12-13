@echo off
setlocal
chcp 65001 >nul
powershell.exe -NoProfile -File "%~dp0start.ps1" %*
set "result=%errorlevel%"
if not "%result%"=="0" echo Check permissions, ports and data\logs.
if not defined QRM_UNATTENDED if not "%result%"=="0" pause
exit /b %result%

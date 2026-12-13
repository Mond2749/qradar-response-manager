@echo off
setlocal
chcp 65001 >nul
powershell.exe -NoProfile -File "%~dp0preflight.ps1" %*
set "result=%errorlevel%"
if not "%result%"=="0" echo Check permissions, ports and data\logs.
if not defined QRM_UNATTENDED pause
exit /b %result%

@echo off
setlocal
chcp 65001 >nul
powershell.exe -NoProfile -File "%~dp0offline.ps1" collect_logs %*
set "result=%errorlevel%"
if not defined QRM_UNATTENDED pause
exit /b %result%

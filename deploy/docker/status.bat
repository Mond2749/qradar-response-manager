@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0offline.ps1" status %*
exit /b %errorlevel%

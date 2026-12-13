@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0offline.ps1" start %*
exit /b %errorlevel%

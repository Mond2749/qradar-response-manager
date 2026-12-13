@echo off
"%~dp0python\python.exe" -B -X utf8 "%~dp0tools\install.py"
exit /b %errorlevel%

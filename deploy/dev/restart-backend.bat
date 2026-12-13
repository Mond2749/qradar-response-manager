@echo off
call "%~dp0stop.bat" %* || exit /b 1
call "%~dp0start.bat" %*

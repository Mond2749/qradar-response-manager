@echo off
setlocal
cd /d "%~dp0frontend" || exit /b 1
set "PATH=%~dp0node;%SystemRoot%\System32;%SystemRoot%"
set "npm_config_update_notifier=false"
set "npm_config_offline=true"
set "npm_config_audit=false"
set "npm_config_fund=false"
set "npm_config_cache=%~dp0npm-cache"
call "%~dp0node\npm.cmd" ci --offline || exit /b 1
call "%~dp0node\npm.cmd" run build || exit /b 1
xcopy "dist\*" "%~dp0www\" /E /I /Y /Q >nul || exit /b 1
echo Offline frontend build OK.

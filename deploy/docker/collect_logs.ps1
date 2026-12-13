& (Join-Path $PSScriptRoot 'offline.ps1') collect_logs @args
exit $LASTEXITCODE

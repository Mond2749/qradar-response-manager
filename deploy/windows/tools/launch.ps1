# Windows PowerShell 5.1. Keep startup diagnostics available before Python loads.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$action = $args[0]
$rest = @($args | Select-Object -Skip 1)
$python = Join-Path $root 'python\python.exe'
$tool = Join-Path $root 'tools\portable.py'
$data = Join-Path $root 'data'
$code = 'CONFIG'
$result = 1
$trace = [Guid]::NewGuid().ToString('N')
try {
    $settings = Get-Content -Encoding UTF8 -Raw -LiteralPath (Join-Path $root 'portable.json') | ConvertFrom-Json
    if ([IO.Path]::IsPathRooted($settings.data_root)) { $data = $settings.data_root }
    else { $data = Join-Path $root $settings.data_root }
    $ports = @([int]$settings.web_port,[int]$settings.postgres_port)
    if ($ports[0] -eq $ports[1] -or ($ports | Where-Object { $_ -lt 1 -or $_ -gt 65535 })) { throw 'CONFIG' }
    $code = 'FILES'
    foreach ($file in @($tool,(Join-Path $root 'backend\app\diagnostics.py'))) {
        if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw 'FILES' }
    }
    $code = 'PYTHON'
    & $python -B -X utf8 -c 'from app import diagnostics' 2>$null
    if ($LASTEXITCODE) { throw 'PYTHON' }
    $code = 'EXEC'
    & $python -B -X utf8 $tool $action @rest
    $result = $LASTEXITCODE
    if (!$result -or $result -eq 1) { exit $result }
} catch { $result = 1 }
$dir = Join-Path $data 'logs'
Write-Host "FAIL $action $code (exit $result) - $dir\startup.log - TROUBLESHOOTING.md"
try {
    [IO.Directory]::CreateDirectory($dir) | Out-Null
    $row = [ordered]@{
        time = [datetime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ss.fffZ')
        level = 'ERROR'
        module = 'startup'
        trace = $trace
        code = $code
        message = "Startup check failed - $code"
        action = $action
        state = 'FAIL'
        exit = $result
    } | ConvertTo-Json -Compress
    foreach ($file in @('startup.log','error.log')) {
        $path = Join-Path $dir $file
        $mb = if ($settings.log_max_mb) { [Math]::Min(100,[Math]::Max(1,[int]$settings.log_max_mb)) } else { 10 }
        $copies = if ($settings.log_backups) { [Math]::Min(20,[Math]::Max(1,[int]$settings.log_backups)) } else { 5 }
        if ((Test-Path -LiteralPath $path) -and (Get-Item -LiteralPath $path).Length + 512 -gt $mb * 1MB) {
            for ($i = $copies; $i -ge 1; $i--) {
                $prev = if ($i -eq 1) { $path } else { "$path.$($i-1)" }
                if (Test-Path -LiteralPath $prev) { Move-Item -LiteralPath $prev -Destination "$path.$i" -Force }
            }
        }
        [IO.File]::AppendAllText($path,$row+[Environment]::NewLine,[Text.UTF8Encoding]::new($false))
    }
} catch { Write-Host 'LOG_WRITE_FAILED' }
exit $result

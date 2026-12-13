param([ValidateSet("load","start","stop","status","diagnose","collect_logs")] [string]$Action, [switch]$Mock)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if ($Action -eq 'load') {
    docker load --input images.tar
    exit $LASTEXITCODE
}
$env:QRM_PROFILE = if ($Mock) {'mock'} else {'empty'}
$project = 'qrm_vdi_' + $env:QRM_PROFILE
$base = @('compose','--project-name',$project,'--file','compose.offline.yaml')
if ($Action -in @('start','diagnose','collect_logs')) {
    New-Item -Path 'data/logs','data/exports' -ItemType Directory -Force | Out-Null
}
if ($Action -in @('diagnose','collect_logs')) {
    docker @base ps
    if (!(Test-Path -LiteralPath ('data/config/' + $env:QRM_PROFILE + '.pwd'))) {
        Write-Host 'No profile created. Check load.bat and start.bat first.'
        exit 1
    }
    docker @base run --rm --no-deps --pull never -T backend python entry.py $Action
    if ($Action -eq 'collect_logs' -and $LASTEXITCODE -eq 0) {
        Write-Host 'ZIP: data/exports'
    }
    exit $LASTEXITCODE
}
switch ($Action) {
    'start' {
        $folder = New-Item -Path 'data/config' -ItemType Directory -Force
        $file = Join-Path $folder.FullName ($env:QRM_PROFILE + '.pwd')
        if (-not (Test-Path -LiteralPath $file)) {
            $bytes = New-Object byte[] 36
            $random = [Security.Cryptography.RandomNumberGenerator]::Create()
            $random.GetBytes($bytes)
            $random.Dispose()
            [IO.File]::WriteAllText($file,[Convert]::ToBase64String($bytes))
        }
        docker @base up --no-build --pull never -d --wait --wait-timeout 120
    }
    'stop' { docker @base stop }
    'status' { docker @base ps }
}
exit $LASTEXITCODE

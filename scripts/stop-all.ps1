# Stops the API and web app windows started by start-all.ps1, then MySQL.
#   -KeepMySql  leaves the database running
param([switch]$KeepMySql)
. (Join-Path $PSScriptRoot '_common.ps1')

$pidFile = Join-Path $RuntimeRoot 'app-pids.txt'
if (Test-Path $pidFile) {
    foreach ($id in Get-Content $pidFile) {
        if ($id -match '^\d+$') {
            # /T also ends the child processes (uvicorn, node) of each window started by start-all.
            & taskkill /PID $id /T /F 2>$null | Out-Null
        }
    }
    Remove-Item $pidFile -Confirm:$false
    Write-Ok 'API and web app stopped.'
} else {
    Write-Warn2 'No processes recorded by start-all.ps1.'
}
if (-not $KeepMySql) { & (Join-Path $PSScriptRoot 'stop-mysql.ps1') }

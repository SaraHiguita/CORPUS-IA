# Encrypted backup of corpus_ai (database + encrypted storage), verified by restoring it into
# the scratch database corpus_ai_restore, then expired backups are pruned.
#   .\scripts\backup.ps1                 -> manual backup
#   .\scripts\backup.ps1 -Scheduled      -> used by the scheduled task (trigger "programada")
# Exit code 0 only when the new backup was verified. See docs\RESPALDOS.md.
param([switch]$Scheduled)
. (Join-Path $PSScriptRoot '_common.ps1')

$backend = Join-Path $ProjectRoot 'backend'
$venvPy = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-PortOpen $MySqlPort)) { throw 'MySQL is not running. Run scripts\start-mysql.ps1' }

Push-Location $backend
try {
    $trigger = 'manual'
    if ($Scheduled) { $trigger = 'programada' }
    Write-Step "Creating and verifying backup ($trigger)..."
    & $venvPy -m app.cli backup --trigger $trigger
    $code = $LASTEXITCODE
    if ($code -ne 0) { throw "Backup failed or could not be verified (exit $code). Check the security center." }
    Write-Step 'Pruning expired backups...'
    & $venvPy -m app.cli backup-prune
    if ($LASTEXITCODE -ne 0) { throw 'Prune failed' }
    Write-Ok 'Backup verified.'
} finally { Pop-Location }

# Cleanly shuts down the local CORPUS AI MySQL instance.
. (Join-Path $PSScriptRoot '_common.ps1')

if (-not (Test-PortOpen $MySqlPort)) { Write-Ok "MySQL is not running"; return }

$rootCnf = Join-Path $SecretsDir 'mysql-root.cnf'
if (-not (Test-Path $rootCnf)) { throw "Missing $rootCnf; cannot authenticate shutdown." }

Write-Step "Stopping MySQL..."
& (Join-Path $MySqlBin 'mysqladmin.exe') "--defaults-extra-file=$rootCnf" shutdown
if ($LASTEXITCODE -ne 0) { throw "mysqladmin shutdown failed" }

$deadline = (Get-Date).AddSeconds(30)
while ((Get-Date) -lt $deadline) {
    if (-not (Test-PortOpen $MySqlPort)) { Write-Ok "MySQL stopped"; return }
    Start-Sleep -Milliseconds 500
}
throw "MySQL did not stop in 30 s"

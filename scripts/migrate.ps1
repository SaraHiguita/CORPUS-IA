# Applies database migrations with the migrator account.
#   .\scripts\migrate.ps1          -> corpus_ai
#   .\scripts\migrate.ps1 -Test    -> corpus_ai_test
param([switch]$Test)
. (Join-Path $PSScriptRoot '_common.ps1')

$backend = Join-Path $ProjectRoot 'backend'
$venvPy = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-PortOpen $MySqlPort)) { throw 'MySQL is not running. Run scripts\start-mysql.ps1' }

Push-Location $backend
try {
    $xargs = @()
    if ($Test) { $xargs = @('-x', 'db=test') }
    Write-Step ("Applying migrations to {0}..." -f $(if ($Test) { 'corpus_ai_test' } else { 'corpus_ai' }))
    & $venvPy -m alembic @xargs upgrade head
    if ($LASTEXITCODE -ne 0) { throw 'Migration failed' }
    if (-not $Test) {
        # New permissions from each phase are added to the system roles of existing organizations.
        & $venvPy -m app.cli sync-roles
        if ($LASTEXITCODE -ne 0) { throw 'Role sync failed' }
    }
    Write-Ok 'Database schema up to date.'
} finally { Pop-Location }

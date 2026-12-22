# Runs the API on 127.0.0.1:8000 (loopback only). Ctrl+C to stop.
#   -TestDatabase  uses corpus_ai_test instead of corpus_ai
param([switch]$TestDatabase)
. (Join-Path $PSScriptRoot '_common.ps1')

$backend = Join-Path $ProjectRoot 'backend'
$venvPy = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) { throw 'Run scripts\setup-backend.ps1 first.' }
if (-not (Test-PortOpen $MySqlPort)) { & (Join-Path $PSScriptRoot 'start-mysql.ps1') }

if ($TestDatabase) { $env:USE_TEST_DATABASE = 'true'; Write-Warn2 'Using the TEST database (corpus_ai_test).' }
Push-Location $backend
try {
    Write-Step 'API on http://127.0.0.1:8000 ...'
    & $venvPy -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-server-header --no-proxy-headers
} finally { Pop-Location }

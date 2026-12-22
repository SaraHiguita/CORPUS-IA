# Installs frontend dependencies exactly as locked in package-lock.json.
. (Join-Path $PSScriptRoot '_common.ps1')

Push-Location (Join-Path $ProjectRoot 'frontend')
try {
    Write-Step 'Installing frontend dependencies (npm ci)...'
    & npm ci --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'npm ci failed' }
    Write-Ok 'Frontend ready.'
} finally { Pop-Location }

# Runs the web app dev server on http://localhost:5173 (proxies /api to 127.0.0.1:8000). Ctrl+C to stop.
. (Join-Path $PSScriptRoot '_common.ps1')

Push-Location (Join-Path $ProjectRoot 'frontend')
try {
    if (-not (Test-Path 'node_modules')) { throw 'Run scripts\setup-frontend.ps1 first.' }
    & npm run dev
} finally { Pop-Location }

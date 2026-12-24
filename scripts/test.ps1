# Runs the full verification suite: backend tests, static security analysis,
# dependency audits, frontend type-check/build and a secret scan of the source tree.
#   -Quick  skips the slow MFA tests (they wait for TOTP time steps)
param([switch]$Quick)
. (Join-Path $PSScriptRoot '_common.ps1')
$ErrorActionPreference = 'Continue'

$backend = Join-Path $ProjectRoot 'backend'
$frontend = Join-Path $ProjectRoot 'frontend'
$venvPy = Join-Path $backend '.venv\Scripts\python.exe'
$results = [ordered]@{}

if (-not (Test-PortOpen $MySqlPort)) { & (Join-Path $PSScriptRoot 'start-mysql.ps1') }

Push-Location $backend
try {
    Write-Step 'pytest (corpus_ai_test)'
    $pyArgs = @('-m', 'pytest', '-q')
    if ($Quick) { $pyArgs += @('--deselect', 'tests/test_mfa.py') }
    & $venvPy @pyArgs
    $results['pytest'] = $LASTEXITCODE

    Write-Step 'bandit (static security analysis)'
    & $venvPy -m bandit -q -r app
    $results['bandit'] = $LASTEXITCODE

    Write-Step 'pip-audit (known vulnerabilities in Python dependencies)'
    # Accepted, documented exception (docs/REGISTRO.md, phase 4): GHSA-rr9w-vmjp-9cg9 is a crash in Pillow's
    # ImageMath integer division. Pillow is only a hard dependency of fpdf2; the app never opens user images,
    # embeds images in PDFs, or uses ImageMath (enforced by tests/test_analytics.py). No fixed release exists yet:
    # remove this ignore as soon as one does.
    & $venvPy -m pip_audit -r requirements.txt --ignore-vuln GHSA-rr9w-vmjp-9cg9
    $results['pip-audit'] = $LASTEXITCODE
} finally { Pop-Location }

Push-Location $frontend
try {
    Write-Step 'npm audit'
    & npm audit --audit-level=low
    $results['npm-audit'] = $LASTEXITCODE

    Write-Step 'frontend lint + type-check + build'
    & npm run lint
    $results['lint'] = $LASTEXITCODE
    & npm run build
    $results['build'] = $LASTEXITCODE
} finally { Pop-Location }

Write-Step 'secret scan (tracked source files)'
$patterns = @('-----BEGIN [A-Z ]*PRIVATE KEY-----', 'JWT_SECRET\s*=\s*\S{20,}', 'MYSQL_\w*PASSWORD\s*=\s*[^\s<$]{8,}',
              'DATA_ENCRYPTION_KEYS\s*=\s*\w+:\S{20,}', 'BACKUP_ENCRYPTION_KEY\s*=\s*[^\s<$]{20,}',
              'sk-[A-Za-z0-9_-]{20,}', 'AKIA[0-9A-Z]{16}', 'ANTHROPIC_API_KEY\s*=\s*[^\s<$]{20,}',
              'OPENROUTER_API_KEY\s*=\s*sk-or-v1-[A-Za-z0-9_-]{20,}',
              'CLIENT_SECRET\s*=\s*[^\s<$]{16,}', 'ya29\.[0-9A-Za-z_-]{20,}', 'eyJ[A-Za-z0-9_-]{20,}\.eyJ[A-Za-z0-9_-]{20,}\.')
$skip = '\\(\.venv|node_modules|dist|\.git|__pycache__|\.pytest_cache)\\'
$hits = Get-ChildItem -Path $ProjectRoot -Recurse -File -Exclude '.env' |
    Where-Object { $_.FullName -notmatch $skip -and $_.Length -lt 2MB } |
    Select-String -Pattern $patterns -List
if ($hits) { $hits | ForEach-Object { Write-Warn2 "$($_.Path):$($_.LineNumber)" }; $results['secret-scan'] = 1 }
else { $results['secret-scan'] = 0 }

Write-Host ''
$failed = 0
foreach ($k in $results.Keys) {
    if ($results[$k] -eq 0) { Write-Ok $k } else { Write-Warn2 "$k FAILED"; $failed++ }
}
if ($failed -gt 0) { exit 1 }

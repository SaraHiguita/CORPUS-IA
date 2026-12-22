# Creates the backend virtual environment and installs pinned dependencies.
. (Join-Path $PSScriptRoot '_common.ps1')

$backend = Join-Path $ProjectRoot 'backend'
$venvPy = Join-Path $backend '.venv\Scripts\python.exe'

if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw 'Python not found. Run scripts\check-deps.ps1' }
if (-not (Test-Path $venvPy)) {
    Write-Step 'Creating virtual environment backend\.venv ...'
    & python -m venv (Join-Path $backend '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'venv creation failed' }
}
Write-Step 'Installing backend dependencies...'
& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install -r (Join-Path $backend 'requirements.txt') --quiet
if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
Write-Ok 'Backend ready.'

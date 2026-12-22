# Verifies the tools CORPUS AI needs. Changes nothing.
. (Join-Path $PSScriptRoot '_common.ps1')
$ErrorActionPreference = 'Continue'

$missing = 0
function Test-Tool([string]$Name, [scriptblock]$Probe, [string]$Hint) {
    try {
        $v = & $Probe 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $v) { throw 'missing' }
        Write-Ok ("{0,-8} {1}" -f $Name, ($v | Select-Object -First 1))
    } catch {
        Write-Warn2 "$Name not found. $Hint"
        $script:missing++
    }
}

Test-Tool 'python' { python --version } 'Install Python 3.12+ (winget install Python.Python.3.13).'
Test-Tool 'node'   { node --version } 'Install Node.js LTS (winget install OpenJS.NodeJS.LTS).'
Test-Tool 'npm'    { npm --version } 'Comes with Node.js.'
Test-Tool 'git'    { git --version } 'Install Git (winget install Git.Git).'
Test-Tool 'mysqld' { & (Join-Path $MySqlBin 'mysqld.exe') --version } 'Install MySQL 8.4 (winget install Oracle.MySQL).'

if (Test-Path $MySqlIni) { Write-Ok "MySQL instance initialized at $MySqlRoot" }
else { Write-Warn2 'MySQL instance not initialized: run scripts\setup-mysql.ps1'; $missing++ }

if (Test-Path (Join-Path $ProjectRoot 'backend\.env')) { Write-Ok 'backend\.env present' }
else { Write-Warn2 'backend\.env missing: run scripts\init-env.ps1'; $missing++ }

if (Test-Path (Join-Path $ProjectRoot 'backend\.venv\Scripts\python.exe')) { Write-Ok 'Python venv present' }
else { Write-Warn2 'Python venv missing: run scripts\setup-backend.ps1'; $missing++ }

if (Test-Path (Join-Path $ProjectRoot 'frontend\node_modules')) { Write-Ok 'Frontend dependencies present' }
else { Write-Warn2 'Frontend dependencies missing: run scripts\setup-frontend.ps1'; $missing++ }

if (Test-PortOpen $MySqlPort) { Write-Ok "MySQL listening on $MySqlPort" } else { Write-Warn2 'MySQL is not running (scripts\start-mysql.ps1)' }

if ($missing -gt 0) { Write-Warn2 "$missing item(s) need attention."; exit 1 }
Write-Ok 'Environment ready.'

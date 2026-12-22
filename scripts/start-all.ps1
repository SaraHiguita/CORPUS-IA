# Starts MySQL, the API and the web app. API and web app open in their own windows;
# their process ids are kept so stop-all.ps1 stops only what this script started.
param([switch]$TestDatabase)
. (Join-Path $PSScriptRoot '_common.ps1')

& (Join-Path $PSScriptRoot 'start-mysql.ps1')
New-Item -ItemType Directory -Force $RuntimeRoot | Out-Null
$pidFile = Join-Path $RuntimeRoot 'app-pids.txt'

$backendArgs = @('-NoExit', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'start-backend.ps1'))
if ($TestDatabase) { $backendArgs += '-TestDatabase' }
$api = Start-Process powershell -ArgumentList $backendArgs -PassThru
$web = Start-Process powershell -ArgumentList @('-NoExit', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'start-frontend.ps1')) -PassThru
Set-Content -Path $pidFile -Value @($api.Id, $web.Id) -Encoding ascii

Write-Ok 'API:  http://127.0.0.1:8000/api/health'
Write-Ok 'Web:  http://localhost:5173'

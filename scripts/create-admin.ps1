# Creates the first organization and its owner account (run once, with real data).
# The temporary password is printed once and must be changed at first login.
#   .\scripts\create-admin.ps1 -OrgName "Empresa S.A.S." -OrgSlug empresa -Email persona@empresa.com -Name "Nombre Apellido"
param(
    [Parameter(Mandatory = $true)][string]$OrgName,
    [Parameter(Mandatory = $true)][string]$OrgSlug,
    [Parameter(Mandatory = $true)][string]$Email,
    [Parameter(Mandatory = $true)][string]$Name
)
. (Join-Path $PSScriptRoot '_common.ps1')

$backend = Join-Path $ProjectRoot 'backend'
$venvPy = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-PortOpen $MySqlPort)) { & (Join-Path $PSScriptRoot 'start-mysql.ps1') }

Push-Location $backend
try {
    & $venvPy -m app.cli bootstrap --org-name $OrgName --org-slug $OrgSlug --email $Email --name $Name
    if ($LASTEXITCODE -ne 0) { throw 'bootstrap failed' }
} finally { Pop-Location }

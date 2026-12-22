# Shared paths and helpers for CORPUS AI PowerShell scripts.
# Windows PowerShell 5.1 compatible. ASCII only on purpose (PS 5.1 reads BOM-less files as ANSI).

$ErrorActionPreference = 'Stop'

$Script:ProjectRoot = Split-Path -Parent $PSScriptRoot
$Script:RuntimeRoot = Join-Path $env:LOCALAPPDATA 'CorpusAI'
$Script:MySqlHome   = 'C:\Program Files\MySQL\MySQL Server 8.4'
$Script:MySqlBin    = Join-Path $MySqlHome 'bin'
$Script:MySqlRoot   = Join-Path $RuntimeRoot 'mysql'
$Script:MySqlData   = Join-Path $MySqlRoot 'data'
$Script:MySqlLogs   = Join-Path $MySqlRoot 'logs'
$Script:MySqlFiles  = Join-Path $MySqlRoot 'files'
$Script:MySqlIni    = Join-Path $MySqlRoot 'my.ini'
$Script:MySqlPid    = Join-Path $MySqlRoot 'mysqld.pid'
$Script:SecretsDir  = Join-Path $RuntimeRoot 'secrets'
$Script:MySqlPort   = 3306

function Write-Step([string]$Message) { Write-Host "[corpus] $Message" -ForegroundColor Cyan }
function Write-Ok([string]$Message)   { Write-Host "[ ok ] $Message" -ForegroundColor Green }
function Write-Warn2([string]$Message){ Write-Host "[warn] $Message" -ForegroundColor Yellow }

function Test-PortOpen([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne(400)
        if ($ok) { $client.EndConnect($iar) }
        return $ok -and $client.Connected
    } catch { return $false } finally { $client.Close() }
}

function New-StrongSecret([int]$Length = 32) {
    # Alphanumeric only: safe inside option files, URLs and .env without escaping.
    $alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'.ToCharArray()
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $bytes = New-Object byte[] ($Length * 2)
    $rng.GetBytes($bytes)
    $chars = for ($i = 0; $i -lt $Length; $i++) {
        $v = [BitConverter]::ToUInt16($bytes, $i * 2)
        $alphabet[$v % $alphabet.Length]
    }
    return -join $chars
}

function Set-OwnerOnlyAcl([string]$Path) {
    # Remove inherited permissions and grant full control only to the current user.
    $who = "$env:USERDOMAIN\$env:USERNAME"
    $perm = if (Test-Path $Path -PathType Container) { '(OI)(CI)F' } else { 'F' }
    & icacls $Path /grant:r "${who}:$perm" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "icacls failed on $Path" }
    & icacls $Path /inheritance:r | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "icacls failed on $Path" }
}

function Write-SecretFile([string]$Path, [string]$Content) {
    [System.IO.File]::WriteAllText($Path, $Content, (New-Object System.Text.UTF8Encoding($false)))
}

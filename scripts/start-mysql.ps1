# Starts the local CORPUS AI MySQL instance (no Windows service, no admin rights needed).
. (Join-Path $PSScriptRoot '_common.ps1')

if (-not (Test-Path $MySqlIni)) { throw "MySQL is not initialized. Run scripts\setup-mysql.ps1 first." }

if (Test-PortOpen $MySqlPort) { Write-Ok "MySQL is already listening on 127.0.0.1:$MySqlPort"; return }

Write-Step "Starting mysqld..."
$mysqld = Join-Path $MySqlBin 'mysqld.exe'
Start-Process -FilePath $mysqld -ArgumentList "--defaults-file=`"$MySqlIni`"" -WindowStyle Hidden | Out-Null

$deadline = (Get-Date).AddSeconds(45)
while ((Get-Date) -lt $deadline) {
    if (Test-PortOpen $MySqlPort) { Write-Ok "MySQL listening on 127.0.0.1:$MySqlPort"; return }
    Start-Sleep -Milliseconds 700
}
throw "MySQL did not start in 45 s. Check $MySqlLogs\mysqld.err"

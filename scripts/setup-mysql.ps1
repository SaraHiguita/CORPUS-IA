# One-time setup of a local MySQL 8.4 instance for CORPUS AI.
# - Data lives in %LOCALAPPDATA%\CorpusAI\mysql (never inside the repository).
# - Listens only on 127.0.0.1, TLS required, LOAD DATA LOCAL disabled.
# - Root password is random and stored in an owner-only secrets folder.
# - Creates least-privilege accounts: migrator (DDL), app (DML), reader (SELECT).
# Safe to re-run: it refuses to touch an existing data directory.
. (Join-Path $PSScriptRoot '_common.ps1')

$mysqld = Join-Path $MySqlBin 'mysqld.exe'
$mysql  = Join-Path $MySqlBin 'mysql.exe'
if (-not (Test-Path $mysqld)) { throw "MySQL 8.4 not found at $MySqlHome. Install it with: winget install --id Oracle.MySQL -e" }

if ((Test-Path $MySqlData) -and (Get-ChildItem $MySqlData -Force | Select-Object -First 1)) {
    Write-Warn2 "Data directory already exists: $MySqlData"
    Write-Warn2 "Nothing to do. Delete it manually only if you really want a fresh instance."
    return
}

if (Test-PortOpen $MySqlPort) { throw "Port $MySqlPort is already in use (another MySQL/MariaDB, e.g. XAMPP?). Stop it first." }

Write-Step "Creating runtime folders in $RuntimeRoot"
foreach ($d in @($RuntimeRoot, $MySqlRoot, $MySqlData, $MySqlLogs, $MySqlFiles, $SecretsDir)) {
    if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d | Out-Null }
}
Set-OwnerOnlyAcl $SecretsDir
Set-OwnerOnlyAcl $MySqlRoot
# mysqld --initialize requires an empty datadir that it creates itself
Remove-Item $MySqlData -Force

$fwd = { param($p) $p -replace '\\', '/' }
$ini = @"
[mysqld]
basedir="$(& $fwd $MySqlHome)"
datadir="$(& $fwd $MySqlData)"
pid-file="$(& $fwd $MySqlPid)"
log-error="$(& $fwd (Join-Path $MySqlLogs 'mysqld.err'))"
secure-file-priv="$(& $fwd $MySqlFiles)"
port=$MySqlPort
bind-address=127.0.0.1
mysqlx=OFF
character-set-server=utf8mb4
collation-server=utf8mb4_0900_ai_ci
default-storage-engine=InnoDB
default-time-zone='+00:00'
sql_mode=STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION,ONLY_FULL_GROUP_BY,ERROR_FOR_DIVISION_BY_ZERO,NO_ZERO_DATE,NO_ZERO_IN_DATE
require_secure_transport=ON
tls_version=TLSv1.2,TLSv1.3
local_infile=OFF
max_connections=100
max_connect_errors=20
innodb_file_per_table=ON
# Lets the migrator account create the append-only triggers while keeping the binary log on.
log_bin_trust_function_creators=ON

[client]
port=$MySqlPort
host=localhost
"@
Write-SecretFile $MySqlIni $ini

Write-Step "Initializing data directory (secure mode, random root password)"
$initOut = Join-Path $SecretsDir 'init.out'
$initErr = Join-Path $SecretsDir 'init.err'
$p = Start-Process -FilePath $mysqld -ArgumentList "--defaults-file=`"$MySqlIni`"", '--initialize', '--console' `
        -NoNewWindow -Wait -PassThru -RedirectStandardOutput $initOut -RedirectStandardError $initErr
$initText = ((Get-Content $initOut -Raw -ErrorAction SilentlyContinue) + "`n" + (Get-Content $initErr -Raw -ErrorAction SilentlyContinue))
if ((-not ($initText -match 'temporary password')) -and (Test-Path (Join-Path $MySqlLogs 'mysqld.err'))) {
    $initText += Get-Content (Join-Path $MySqlLogs 'mysqld.err') -Raw
}
Remove-Item $initOut, $initErr -Force -ErrorAction SilentlyContinue
if ($p.ExitCode -ne 0) { throw "mysqld --initialize failed (exit $($p.ExitCode)). See $MySqlLogs\mysqld.err" }

$m = [regex]::Match($initText, 'temporary password is generated for root@localhost:\s*(\S+)')
if (-not $m.Success) { throw "Could not read the temporary root password. See $MySqlLogs\mysqld.err" }
$tempRoot = $m.Groups[1].Value
Write-Ok "Data directory initialized"

& (Join-Path $PSScriptRoot 'start-mysql.ps1')

function Write-ClientCnf([string]$Path, [string]$User, [string]$Password) {
    $escaped = $Password.Replace('\', '\\').Replace('"', '\"')
    Write-SecretFile $Path "[client]`nuser=$User`npassword=`"$escaped`"`nhost=localhost`nport=$MySqlPort`nssl-mode=REQUIRED`n"
}
function Invoke-Sql([string]$Cnf, [string]$Sql, [switch]$Expired) {
    $args2 = @("--defaults-extra-file=$Cnf", '--batch', '--silent')
    if ($Expired) { $args2 += '--connect-expired-password' }
    $Sql | & $mysql @args2
    if ($LASTEXITCODE -ne 0) { throw "SQL execution failed" }
}

$rootPass     = New-StrongSecret 32
$migratorPass = New-StrongSecret 32
$appPass      = New-StrongSecret 32
$readerPass   = New-StrongSecret 32

$tmpCnf = Join-Path $SecretsDir 'tmp-root.cnf'
Write-ClientCnf $tmpCnf 'root' $tempRoot
Write-Step "Rotating root password"
Invoke-Sql $tmpCnf "ALTER USER 'root'@'localhost' IDENTIFIED BY '$rootPass';" -Expired
Remove-Item $tmpCnf -Force

$rootCnf = Join-Path $SecretsDir 'mysql-root.cnf'
Write-ClientCnf $rootCnf 'root' $rootPass

Write-Step "Creating databases and least-privilege accounts"
$sql = @"
CREATE DATABASE IF NOT EXISTS corpus_ai CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE IF NOT EXISTS corpus_ai_test CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE USER 'corpus_migrator'@'localhost' IDENTIFIED BY '$migratorPass' REQUIRE SSL;
CREATE USER 'corpus_app'@'localhost'      IDENTIFIED BY '$appPass'      REQUIRE SSL;
CREATE USER 'corpus_reader'@'localhost'   IDENTIFIED BY '$readerPass'   REQUIRE SSL;

GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES, CREATE VIEW, SHOW VIEW, TRIGGER
  ON corpus_ai.* TO 'corpus_migrator'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES, CREATE VIEW, SHOW VIEW, TRIGGER
  ON corpus_ai_test.* TO 'corpus_migrator'@'localhost';

GRANT SELECT, INSERT, UPDATE, DELETE ON corpus_ai.*      TO 'corpus_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON corpus_ai_test.* TO 'corpus_app'@'localhost';

GRANT SELECT ON corpus_ai.*      TO 'corpus_reader'@'localhost';
GRANT SELECT ON corpus_ai_test.* TO 'corpus_reader'@'localhost';

ALTER USER 'corpus_app'@'localhost'      WITH MAX_USER_CONNECTIONS 40;
ALTER USER 'corpus_reader'@'localhost'   WITH MAX_USER_CONNECTIONS 10;
ALTER USER 'corpus_migrator'@'localhost' WITH MAX_USER_CONNECTIONS 5;
FLUSH PRIVILEGES;
"@
Invoke-Sql $rootCnf $sql

$caPath = (Join-Path $MySqlData 'ca.pem') -replace '\\', '/'
$envOut = @"
# Generated by scripts\setup-mysql.ps1 - DO NOT COMMIT. Owner-only folder.
MYSQL_HOST=localhost
MYSQL_PORT=$MySqlPort
MYSQL_DATABASE=corpus_ai
MYSQL_TEST_DATABASE=corpus_ai_test
MYSQL_SSL_CA=$caPath
MYSQL_APP_USER=corpus_app
MYSQL_APP_PASSWORD=$appPass
MYSQL_MIGRATOR_USER=corpus_migrator
MYSQL_MIGRATOR_PASSWORD=$migratorPass
MYSQL_READER_USER=corpus_reader
MYSQL_READER_PASSWORD=$readerPass
"@
Write-SecretFile (Join-Path $SecretsDir 'mysql.env') $envOut

Write-Ok "MySQL ready on 127.0.0.1:$MySqlPort (TLS required)"
Write-Ok "Secrets stored in $SecretsDir (owner-only ACL). Passwords were not printed."

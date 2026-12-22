# One-time setup for encrypted backups and restore verification (phase 8). Uses the MySQL root
# credentials kept in the owner-only secrets folder by setup-mysql.ps1.
# - corpus_backup:  read-only account used by mysqldump (SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT).
# - corpus_restore: full rights ONLY on the scratch database corpus_ai_restore, where every backup
#                   is restored and checked before it is considered valid.
# - BACKUP_ENCRYPTION_KEY: AES-256 key for backup files, separate from the data keys.
# Passwords and keys are appended to backend\.env (owner-only) and never printed.
# Safe to run again: existing accounts get new passwords and .env is updated.
. (Join-Path $PSScriptRoot '_common.ps1')

$rootCnf = Join-Path $SecretsDir 'mysql-root.cnf'
$envPath = Join-Path $ProjectRoot 'backend\.env'
if (-not (Test-Path $rootCnf)) { throw "Missing $rootCnf. Run scripts\setup-mysql.ps1 first." }
if (-not (Test-Path $envPath)) { throw 'Missing backend\.env. Run scripts\init-env.ps1 first.' }
if (-not (Test-PortOpen $MySqlPort)) { & (Join-Path $PSScriptRoot 'start-mysql.ps1') }

$mysql = Join-Path $MySqlBin 'mysql.exe'
$backupPass  = New-StrongSecret 32
$restorePass = New-StrongSecret 32

$sql = @"
CREATE DATABASE IF NOT EXISTS corpus_ai_restore CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER IF NOT EXISTS 'corpus_backup'@'localhost' IDENTIFIED BY '$backupPass' REQUIRE SSL;
CREATE USER IF NOT EXISTS 'corpus_restore'@'localhost' IDENTIFIED BY '$restorePass' REQUIRE SSL;
ALTER USER 'corpus_backup'@'localhost' IDENTIFIED BY '$backupPass' REQUIRE SSL WITH MAX_USER_CONNECTIONS 2;
ALTER USER 'corpus_restore'@'localhost' IDENTIFIED BY '$restorePass' REQUIRE SSL WITH MAX_USER_CONNECTIONS 2;
GRANT SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT ON corpus_ai.* TO 'corpus_backup'@'localhost';
GRANT SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT ON corpus_ai_test.* TO 'corpus_backup'@'localhost';
GRANT ALL PRIVILEGES ON corpus_ai_restore.* TO 'corpus_restore'@'localhost';
FLUSH PRIVILEGES;
"@
Write-Step 'Creating the backup and restore-check accounts'
$sql | & $mysql "--defaults-extra-file=$rootCnf" --batch --silent
if ($LASTEXITCODE -ne 0) { throw 'SQL execution failed' }

$backupDir = Join-Path $RuntimeRoot 'backups'
if (-not (Test-Path $backupDir)) { New-Item -ItemType Directory -Path $backupDir | Out-Null }
Set-OwnerOnlyAcl $backupDir

$lines = [System.Collections.Generic.List[string]]::new()
foreach ($l in [System.IO.File]::ReadAllLines($envPath)) {
    if ($l -notmatch '^(MYSQL_BACKUP_|MYSQL_RESTORE_)') { $lines.Add($l) }
}
$hasKey = $lines | Where-Object { $_ -match '^BACKUP_ENCRYPTION_KEY=' }
$lines.Add('MYSQL_BACKUP_USER=corpus_backup')
$lines.Add("MYSQL_BACKUP_PASSWORD=$backupPass")
$lines.Add('MYSQL_RESTORE_USER=corpus_restore')
$lines.Add("MYSQL_RESTORE_PASSWORD=$restorePass")
$lines.Add('MYSQL_RESTORE_DATABASE=corpus_ai_restore')
if (-not $hasKey) {
    # Never rotated here: older backups would become unreadable. Rotation is a deliberate action.
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $key = New-Object byte[] 32
    $rng.GetBytes($key)
    $lines.Add('BACKUP_ENCRYPTION_KEY=' + [Convert]::ToBase64String($key))
}
Write-SecretFile $envPath (($lines -join "`n") + "`n")
Set-OwnerOnlyAcl $envPath

Write-Ok "Backup accounts ready; backups folder: $backupDir (owner-only)"
Write-Warn2 'Keep an offline copy of BACKUP_ENCRYPTION_KEY and DATA_ENCRYPTION_KEYS: a backup cannot be read or used without them.'

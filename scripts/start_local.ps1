<#
.SYNOPSIS
    Starts the entire Ledgerline stack locally on Windows WITHOUT Docker.
    Manages PostgreSQL 16, Mailpit, SQL migrations, frontend build, and FastAPI + SPA server.
#>
param(
    [switch]$WithScheduler
)
$ErrorActionPreference = 'Stop'

$RootDir = Split-Path -Parent $PSScriptRoot
$ToolsDir = Join-Path $env:LOCALAPPDATA "ledgerline-tools"
$PgBin = Join-Path $ToolsDir "pgsql\bin"
$PgData = Join-Path $ToolsDir "pgdata"
$MailpitExe = Join-Path $ToolsDir "mailpit\mailpit.exe"

Write-Host "=== Ledgerline Local Non-Docker Launcher ===" -ForegroundColor Cyan

# 1. Locate PostgreSQL 16 (system PATH or portable tools folder)
if (-not (Test-Path (Join-Path $PgBin "postgres.exe"))) {
    $sysPg = Get-Command postgres -ErrorAction SilentlyContinue
    if ($sysPg) {
        $PgBin = Split-Path -Parent $sysPg.Source
    } else {
        New-Item -ItemType Directory -Force -Path $ToolsDir | Out-Null
        $pgZip = Join-Path $ToolsDir "pgsql16.zip"
        Write-Host "Downloading PostgreSQL 16.16 portable binaries to $ToolsDir..."
        curl.exe -fsSL -L "https://get.enterprisedb.com/postgresql/postgresql-16.16-2-windows-x64-binaries.zip" -o $pgZip
        Expand-Archive -Path $pgZip -DestinationPath $ToolsDir -Force
        Remove-Item $pgZip -Force
    }
}

# 2. Locate or download Mailpit
if (-not (Test-Path $MailpitExe)) {
    $sysMp = Get-Command mailpit -ErrorAction SilentlyContinue
    if ($sysMp) {
        $MailpitExe = $sysMp.Source
    } else {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $MailpitExe) | Out-Null
        $mpZip = Join-Path $ToolsDir "mailpit.zip"
        Write-Host "Downloading Mailpit to $ToolsDir..."
        curl.exe -fsSL -L "https://github.com/axllent/mailpit/releases/download/v1.34.0/mailpit-windows-amd64.zip" -o $mpZip
        Expand-Archive -Path $mpZip -DestinationPath (Split-Path -Parent $MailpitExe) -Force
        Remove-Item $mpZip -Force
    }
}

# 3. Initialize and start PostgreSQL 16 if not already listening on 5432
$pgReady = $false
try {
    & (Join-Path $PgBin "pg_isready.exe") -h 127.0.0.1 -p 5432 | Out-Null
    if ($LASTEXITCODE -eq 0) { $pgReady = $true }
} catch {}

if (-not $pgReady) {
    if (-not (Test-Path (Join-Path $PgData "PG_VERSION"))) {
        Write-Host "Initializing PostgreSQL 16 cluster at $PgData..."
        & (Join-Path $PgBin "initdb.exe") -D $PgData -U postgres -E UTF8 --locale=C -A trust
    }
    Write-Host "Starting PostgreSQL 16..."
    & (Join-Path $PgBin "pg_ctl.exe") -D $PgData -l (Join-Path $ToolsDir "postgres.log") -o "-p 5432 -h 127.0.0.1" start
    Start-Sleep -Seconds 2
}

# 4. Ensure .env exists
$EnvPath = Join-Path $RootDir ".env"
if (-not (Test-Path $EnvPath)) {
    Copy-Item (Join-Path $RootDir ".env.example") $EnvPath
    (Get-Content $EnvPath) -replace "localhost:5432", "127.0.0.1:5432" | Set-Content $EnvPath
}

# 5. Ensure roles and databases exist
$psql = Join-Path $PgBin "psql.exe"
& $psql -h 127.0.0.1 -U postgres -d postgres -c "DO `$`$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ledgerline_migrator') THEN CREATE ROLE ledgerline_migrator LOGIN PASSWORD 'ledgerline_migrator_dev_pw'; END IF; IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ledgerline_app') THEN CREATE ROLE ledgerline_app LOGIN PASSWORD 'ledgerline_app_dev_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE; END IF; END `$`$;" | Out-Null
$dbExists = & $psql -h 127.0.0.1 -U postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='ledgerline'"
if ($dbExists -ne "1") {
    & $psql -h 127.0.0.1 -U postgres -d postgres -c "CREATE DATABASE ledgerline OWNER ledgerline_migrator;" | Out-Null
    & $psql -h 127.0.0.1 -U postgres -d ledgerline -c "GRANT ALL ON SCHEMA public TO ledgerline_migrator;" | Out-Null
}

# 6. Start Mailpit in background if port 8025 not open
$mpListening = Get-NetTCPConnection -LocalPort 8025 -State Listen -ErrorAction SilentlyContinue
if (-not $mpListening) {
    Write-Host "Starting Mailpit on 127.0.0.1:1025 (SMTP) & http://127.0.0.1:8025 (UI)..."
    Start-Process -FilePath $MailpitExe -ArgumentList "--smtp 127.0.0.1:1025 --listen 127.0.0.1:8025" -WindowStyle Hidden
}

# 7. Build frontend if needed
$DistIndex = Join-Path $RootDir "frontend\dist\index.html"
if (-not (Test-Path $DistIndex)) {
    Write-Host "Building React frontend..."
    Push-Location (Join-Path $RootDir "frontend")
    npm install
    npm run build
    Pop-Location
}

# 8. Install backend deps & run migrations
Push-Location (Join-Path $RootDir "backend")
python -m pip install -r requirements.txt
$env:MIGRATION_DATABASE_URL = "postgresql://ledgerline_migrator:ledgerline_migrator_dev_pw@127.0.0.1:5432/ledgerline"
python app/jobs/migrate.py

if ($WithScheduler) {
    Write-Host "Starting background reconciliation scheduler..."
    Start-Process -FilePath "python" -ArgumentList "app/jobs/scheduler.py" -WorkingDirectory (Join-Path $RootDir "backend") -WindowStyle Hidden
}

Write-Host ""
Write-Host "Ledgerline is starting at http://127.0.0.1:8000" -ForegroundColor Green
Write-Host "Mailpit inbox UI at http://127.0.0.1:8025" -ForegroundColor Green
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
Pop-Location

# Local run without Docker: a private PostgreSQL cluster in .\local\pgdata plus the backend serving the built frontend.
# start.bat -> .\scripts\local.ps1 start ; stop.bat -> .\scripts\local.ps1 stop
param(
    [ValidateSet("start", "stop")] [string]$Action = "start",
    [switch]$Rebuild
)

# Native tools (pg_ctl, initdb, npm) print notices to stderr; failures are caught by exit codes instead.
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$Root = Split-Path -Parent $PSScriptRoot
$PgBin = if ($env:PG_BIN) { $env:PG_BIN } else { "C:\Users\77774\pgsql\pgsql\bin" }
$PgData = Join-Path $Root "local\pgdata"
$PgLog = Join-Path $Root "local\postgres.log"
$PgPort = 5442
$AppPort = 8000
$Python = Join-Path $Root "backend\.venv\Scripts\python.exe"
$Frontend = Join-Path $Root "frontend"
$Dist = Join-Path $Frontend "dist"
$Databases = @("nutrition_db", "nutrition_backups")

function Say([string]$text, [string]$color = "Gray") { Write-Host $text -ForegroundColor $color }

function Fail([string]$text) {
    Say $text "Red"
    exit 1
}

function Pg([string]$exe) {
    $path = Join-Path $PgBin "$exe.exe"
    if (-not (Test-Path $path)) { Fail "Не найден $path. Укажите папку bin PostgreSQL в переменной PG_BIN." }
    return $path
}

function Test-PgRunning {
    & (Pg "pg_ctl") status -D $PgData *> $null
    return $LASTEXITCODE -eq 0
}

function Stop-Pg {
    if ((Test-Path (Join-Path $PgData "PG_VERSION")) -and (Test-PgRunning)) {
        & (Pg "pg_ctl") stop -D $PgData -m fast -w *> $null
        Say "PostgreSQL остановлен." "Green"
    }
}

function Start-Pg {
    if (-not (Test-Path (Join-Path $PgData "PG_VERSION"))) {
        Say "Первый запуск: создаю базу в local\pgdata..." "Cyan"
        New-Item -ItemType Directory -Force -Path (Split-Path $PgData) | Out-Null
        & (Pg "initdb") -D $PgData -U postgres -A trust -E UTF8 --locale=C *> $null
        if ($LASTEXITCODE -ne 0) { Fail "initdb завершился с ошибкой" }
        Add-Content -Path (Join-Path $PgData "postgresql.conf") -Value "`nport = $PgPort`nlisten_addresses = 'localhost'`ntimezone = 'Asia/Qyzylorda'"
    }
    if (-not (Test-PgRunning)) {
        & (Pg "pg_ctl") start -D $PgData -l $PgLog -w *> $null
        if ($LASTEXITCODE -ne 0) { Fail "PostgreSQL не запустился, подробности в local\postgres.log" }
    }
    foreach ($db in $Databases) {
        $exists = & (Pg "psql") -h localhost -p $PgPort -U postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$db'"
        if ("$exists".Trim() -ne "1") {
            & (Pg "psql") -h localhost -p $PgPort -U postgres -d postgres -qc "CREATE DATABASE $db" *> $null
            if ($LASTEXITCODE -ne 0) { Fail "Не удалось создать базу $db" }
            Say "Создана база $db" "Cyan"
        }
    }
    Say "PostgreSQL работает на localhost:$PgPort" "Green"
}

function Update-Frontend {
    $index = Join-Path $Dist "index.html"
    $builtAt = if (Test-Path $index) { (Get-Item $index).LastWriteTime } else { [datetime]::MinValue }
    $changedAt = (Get-ChildItem $Frontend -Recurse -File -Include *.ts, *.tsx, *.css, *.html, *.json -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch '\\(node_modules|dist|dev-dist)\\' } |
        Measure-Object LastWriteTime -Maximum).Maximum
    if (-not $Rebuild -and $changedAt -le $builtAt) { return }
    Say "Собираю интерфейс (npm run build)..." "Cyan"
    Push-Location $Frontend
    try {
        if (-not (Test-Path "node_modules")) { npm ci }
        npm run build
        if ($LASTEXITCODE -ne 0) { Fail "Сборка интерфейса не удалась" }
    } finally { Pop-Location }
}

function Import-DotEnv {
    $file = Join-Path $Root ".env"
    if (-not (Test-Path $file)) { return }
    foreach ($line in Get-Content $file -Encoding UTF8) {
        if ($line -match '^\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)$' -and $Matches[1] -notlike "SERVER_*") {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim().Trim('"'), "Process")
        }
    }
}

if ($Action -eq "stop") {
    Get-NetTCPConnection -State Listen -LocalPort $AppPort -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
    Stop-Pg
    exit 0
}

if (-not (Test-Path $Python)) { Fail "Нет окружения backend\.venv. Создайте: python -m venv backend\.venv, затем backend\.venv\Scripts\pip install -r backend\requirements.txt" }

Start-Pg
Update-Frontend
Import-DotEnv
$env:DATABASE_URL = "postgresql+asyncpg://postgres@localhost:$PgPort/nutrition_db"
$env:BACKUP_DATABASE_URL = "postgresql+asyncpg://postgres@localhost:$PgPort/nutrition_backups"
$env:GOOGLE_TOKEN_PATH = Join-Path $Root "secrets\token.json"
$env:GITHUB_TOKEN_PATH = Join-Path $Root "secrets\github_token"
$env:FRONTEND_DIST = $Dist
$env:PYTHONUNBUFFERED = "1"
$env:PYTHONIOENCODING = "utf-8"

Say ""
Say "Внимание: локальная версия включает Telegram-бота и Google Drive." "Yellow"
Say "Сервер anemobook.duckdns.org в это время должен быть остановлен, иначе бот и бэкапы будут конфликтовать." "Yellow"
Say ""

Push-Location (Join-Path $Root "backend")
try {
    & $Python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { Fail "Миграции не применились" }
    Start-Job -ScriptBlock { param($url) Start-Sleep 4; Start-Process $url } -ArgumentList "http://localhost:$AppPort" | Out-Null
    Say "AnemoBook: http://localhost:$AppPort  (Ctrl+C — остановить)" "Green"
    & $Python -m uvicorn app.main:app --host 127.0.0.1 --port $AppPort
} finally {
    Pop-Location
    Stop-Pg
}

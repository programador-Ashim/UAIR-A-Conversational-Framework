# Rebuilds the local mock database from scratch. DATA-DESTRUCTIVE.
# Run from the cloned repo after reviewing database/README.md.
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$db = Join-Path $repo 'database'
if (-not (Test-Path (Join-Path $db 'docker-compose.yml'))) { throw 'Missing database/docker-compose.yml. Copy agent/ beside database/ in the team repo.' }
Write-Host 'WARNING: This rebuilds database tables in the local mock DB and may remove existing data.' -ForegroundColor Yellow
$reply = Read-Host 'Type REBUILD to continue'
if ($reply -cne 'REBUILD') { Write-Host 'Cancelled.'; exit 0 }
Push-Location $db
try {
  docker compose up -d
  if ($LASTEXITCODE -ne 0) { throw 'docker compose up failed' }
  $healthy = $false
  for ($i=0; $i -lt 45; $i++) {
    docker compose exec -T db pg_isready -U postgres -d utica *> $null
    if ($LASTEXITCODE -eq 0) { $healthy = $true; break }
    Start-Sleep -Seconds 1
  }
  if (-not $healthy) { throw 'Postgres did not become ready' }
  cmd /c 'docker compose exec -T db psql -q -U postgres -d utica -v ON_ERROR_STOP=1 < sql/01_schema.sql'
  if ($LASTEXITCODE -ne 0) { throw 'Schema failed' }
  $env:PGHOST='localhost'; $env:PGPORT='5432'; $env:PGUSER='postgres'; $env:PGPASSWORD='utica'; $env:PGDATABASE='utica'
  python load.py --mock
  if ($LASTEXITCODE -ne 0) { throw 'Mock data loader failed' }
  cmd /c 'docker compose exec -T db psql -q -U postgres -d utica -v ON_ERROR_STOP=1 < sql/02_views.sql'
  if ($LASTEXITCODE -ne 0) { throw 'Views failed' }
  python checks.py
  if ($LASTEXITCODE -ne 0) { throw 'Database checks failed' }
} finally { Pop-Location }

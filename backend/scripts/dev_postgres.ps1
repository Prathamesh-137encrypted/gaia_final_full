<#
.SYNOPSIS
  Throwaway DEV PostgreSQL cluster for GAIA (inside backend\.devpg, port 54329, trust auth, no password).
  It uses your installed PostgreSQL binaries (with pgvector) but never touches your real databases.

.EXAMPLE
  .\scripts\dev_postgres.ps1 -Action start     # init on first run, start, create gaia_dev + gaia_test
  .\scripts\dev_postgres.ps1 -Action status
  .\scripts\dev_postgres.ps1 -Action stop

  Dev DSN: postgresql+psycopg://postgres@127.0.0.1:54329/gaia_dev
#>
param(
  [ValidateSet("init", "start", "stop", "status")] [string] $Action = "start",
  [string] $Bin = "",
  [int] $Port = 54329
)

$ErrorActionPreference = "Stop"
$Backend = Split-Path -Parent $PSScriptRoot
$Data = Join-Path $Backend ".devpg"

if (-not $Bin) {
  if ($env:PG_BIN) { $Bin = $env:PG_BIN }
  elseif (Test-Path "E:\Program Files\PostgreSQL\18\bin") { $Bin = "E:\Program Files\PostgreSQL\18\bin" }
  else { $Bin = Split-Path -Parent (Get-Command psql -ErrorAction Stop).Source }
}
$pgctl = Join-Path $Bin "pg_ctl.exe"; $initdb = Join-Path $Bin "initdb.exe"
$postgres = Join-Path $Bin "postgres.exe"; $psql = Join-Path $Bin "psql.exe"; $isready = Join-Path $Bin "pg_isready.exe"

function Test-Up { & $isready -h 127.0.0.1 -p $Port -q 2>$null; return ($LASTEXITCODE -eq 0) }

function Initialize-Cluster {
  if (Test-Path (Join-Path $Data "PG_VERSION")) { Write-Host "cluster already initialised: $Data"; return }
  Write-Host "initialising cluster in $Data ..."
  & $initdb -D $Data -U postgres -A trust -E UTF8 | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "initdb failed" }
}

function Start-Cluster {
  if (Test-Up) { Write-Host "already running on port $Port"; return }
  Initialize-Cluster
  # Start postgres.exe directly with redirected output: pg_ctl would keep this shell's pipes open and hang.
  $log = Join-Path $Data "server.log"
  Start-Process -FilePath $postgres -ArgumentList @("-D", "`"$Data`"", "-p", "$Port") `
    -RedirectStandardOutput (Join-Path $Data "stdout.log") -RedirectStandardError $log -WindowStyle Hidden | Out-Null
  for ($i = 0; $i -lt 60; $i++) { if (Test-Up) { break }; Start-Sleep -Milliseconds 500 }
  if (-not (Test-Up)) { throw "server did not come up; see $log" }
  foreach ($db in "gaia_dev", "gaia_test") {
    $exists = & $psql -h 127.0.0.1 -p $Port -U postgres -d template1 -tAc "SELECT 1 FROM pg_database WHERE datname='$db'"
    if (-not $exists) { & $psql -h 127.0.0.1 -p $Port -U postgres -d template1 -c "CREATE DATABASE $db" | Out-Null }
    & $psql -h 127.0.0.1 -p $Port -U postgres -d $db -c "CREATE EXTENSION IF NOT EXISTS vector" -c "CREATE EXTENSION IF NOT EXISTS pg_trgm" | Out-Null
  }
  Write-Host "dev PostgreSQL is up on 127.0.0.1:$Port (databases: gaia_dev, gaia_test; pgvector enabled)"
}

switch ($Action) {
  "init"   { Initialize-Cluster }
  "start"  { Start-Cluster }
  "status" { if (Test-Up) { Write-Host "running on port $Port" } else { Write-Host "not running"; exit 1 } }
  "stop"   { if (Test-Up) { & $pgctl -D $Data stop -m fast | Out-Null; Write-Host "stopped" } else { Write-Host "not running" } }
}

<#
.SYNOPSIS
  Throwaway DEV PostgreSQL cluster for GAIA (port 54329, trust auth, no password).
  Uses installed PostgreSQL binaries (with pgvector) when present, otherwise falls back
  to the isolated Docker container `gaia-unified-postgres` (`pgvector/pgvector:pg16`).
  Never touches existing host or gaia_backend databases.

.EXAMPLE
  .\scripts\dev_postgres.ps1 -Action start     # start and ensure gaia_dev + gaia_test
  .\scripts\dev_postgres.ps1 -Action status
  .\scripts\dev_postgres.ps1 -Action stop

  Dev DSN: postgresql+psycopg://postgres@127.0.0.1:54329/gaia_dev
#>
param(
  [ValidateSet("init", "start", "stop", "status")] [string] $Action = "start",
  [ValidateSet("auto", "native", "docker")] [string] $Engine = "auto",
  [string] $Bin = "",
  [int] $Port = 54329
)

$ErrorActionPreference = "Stop"
$Backend = Split-Path -Parent $PSScriptRoot
$Data = Join-Path $Backend ".devpg"
$ContainerName = "gaia-unified-postgres"
$VolumeName = "gaia_unified_pgdata"
$ImageName = "pgvector/pgvector:pg16"

function Find-NativeBin {
  if ($Bin) { return $Bin }
  if ($env:PG_BIN) { return $env:PG_BIN }
  if (Test-Path "E:\Program Files\PostgreSQL\18\bin\pg_ctl.exe") { return "E:\Program Files\PostgreSQL\18\bin" }
  $cmd = Get-Command psql -ErrorAction SilentlyContinue
  if ($cmd) {
    $cand = Split-Path -Parent $cmd.Source
    if (Test-Path (Join-Path $cand "pg_ctl.exe")) { return $cand }
  }
  return $null
}

$ResolvedBin = $null
if ($Engine -ne "docker") {
  $ResolvedBin = Find-NativeBin
  if ($Engine -eq "native" -and -not $ResolvedBin) {
    throw "PostgreSQL native binaries not found. Provide -Bin, set PG_BIN, or use -Engine docker."
  }
}

$UseDocker = ($Engine -eq "docker") -or (-not $ResolvedBin)

if (-not $UseDocker) {
  $pgctl = Join-Path $ResolvedBin "pg_ctl.exe"
  $initdb = Join-Path $ResolvedBin "initdb.exe"
  $postgres = Join-Path $ResolvedBin "postgres.exe"
  $psql = Join-Path $ResolvedBin "psql.exe"
  $isready = Join-Path $ResolvedBin "pg_isready.exe"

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
    Write-Host "dev PostgreSQL (native) is up on 127.0.0.1:$Port (databases: gaia_dev, gaia_test; pgvector enabled)"
  }

  switch ($Action) {
    "init"   { Initialize-Cluster }
    "start"  { Start-Cluster }
    "status" { if (Test-Up) { Write-Host "running on port $Port" } else { Write-Host "not running"; exit 1 } }
    "stop"   { if (Test-Up) { & $pgctl -D $Data stop -m fast | Out-Null; Write-Host "stopped" } else { Write-Host "not running" } }
  }
} else {
  $docker = Get-Command docker -ErrorAction SilentlyContinue
  if (-not $docker) { throw "Neither native PostgreSQL binaries nor docker CLI found." }

  function Test-DockerUp {
    cmd /c "docker exec $ContainerName pg_isready -U postgres >nul 2>nul"
    return ($LASTEXITCODE -eq 0)
  }

  function Ensure-DockerContainer {
    $existing = docker ps -a --filter "name=^/$ContainerName$" --format "{{.Names}}" 2>$null
    if (-not $existing) {
      Write-Host "creating isolated Docker PostgreSQL container $ContainerName on 127.0.0.1:$Port ..."
      docker run -d --name $ContainerName `
        -e POSTGRES_USER=postgres `
        -e POSTGRES_HOST_AUTH_METHOD=trust `
        -e POSTGRES_DB=gaia_dev `
        -p "127.0.0.1:${Port}:5432" `
        -v "${VolumeName}:/var/lib/postgresql/data" `
        $ImageName | Out-Null
      if ($LASTEXITCODE -ne 0) { throw "docker run $ContainerName failed" }
    } elseif ($Action -eq "start") {
      $running = docker ps --filter "name=^/$ContainerName$" --format "{{.Names}}" 2>$null
      if (-not $running) {
        docker start $ContainerName | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "docker start $ContainerName failed" }
      }
    }
  }

  function Start-DockerCluster {
    cmd /c "docker info >nul 2>nul"
    if ($LASTEXITCODE -ne 0) { throw "Docker daemon is not running. Start Docker Desktop first." }
    Ensure-DockerContainer
    for ($i = 0; $i -lt 60; $i++) { if (Test-DockerUp) { break }; Start-Sleep -Milliseconds 500 }
    if (-not (Test-DockerUp)) { throw "Docker container $ContainerName did not become ready" }
    foreach ($db in "gaia_dev", "gaia_test") {
      $exists = (docker exec $ContainerName psql -U postgres -d template1 -tAc "SELECT 1 FROM pg_database WHERE datname='$db'").Trim()
      if ($exists -ne "1") {
        docker exec $ContainerName psql -U postgres -d template1 -c "CREATE DATABASE $db" | Out-Null
      }
      docker exec $ContainerName psql -U postgres -d $db -c "CREATE EXTENSION IF NOT EXISTS vector" -c "CREATE EXTENSION IF NOT EXISTS pg_trgm" | Out-Null
    }
    Write-Host "dev PostgreSQL (Docker $ContainerName) is up on 127.0.0.1:$Port (databases: gaia_dev, gaia_test; pgvector enabled)"
  }

  switch ($Action) {
    "init"   { Start-DockerCluster }
    "start"  { Start-DockerCluster }
    "status" { if (Test-DockerUp) { Write-Host "running on port $Port (docker: $ContainerName)" } else { Write-Host "not running"; exit 1 } }
    "stop"   { docker stop $ContainerName 1>$null 2>$null; if ($LASTEXITCODE -eq 0) { Write-Host "stopped $ContainerName" } else { Write-Host "not running" } }
  }
}

<#
.SYNOPSIS
  Start the GAIA agents service (FastAPI/uvicorn) on port 8010.

.DESCRIPTION
  Reads configuration from agents\.env (never printed). Start llama-server first (scripts\start_llama.ps1); the agents
  recover automatically if llama-server is restarted later, so the order is not critical.
  -Foreground runs in this window; the default runs in the background (PID in .run\agents.pid, log in .run\agents.log).
#>
param(
    [int]$Port = 8010,
    [string]$BindHost = "127.0.0.1",
    [switch]$Foreground,
    [int]$WaitSeconds = 60
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$run = Join-Path $root ".run"
New-Item -ItemType Directory -Force $run | Out-Null
$pidFile = Join-Path $run "agents.pid"
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Virtualenv missing. Run:  python -m venv .venv ; .venv\Scripts\pip install -r requirements.txt" }
if (-not (Test-Path (Join-Path $root ".env"))) { Write-Host "WARNING: agents\.env not found - copy .env.example to .env first." -ForegroundColor Yellow }

function Test-Health {
    try { return (Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 }
    catch { return $false }
}
if (Test-Health) { Write-Host "Agents already running on port $Port."; exit 0 }

Set-Location $root
$uv = @("-m", "uvicorn", "gaia_agents.main:app", "--host", $BindHost, "--port", $Port)
if ($Foreground) { & $py @uv; exit $LASTEXITCODE }

$log = Join-Path $run "agents.log"
$p = Start-Process -FilePath $py -ArgumentList $uv -WorkingDirectory $root -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $log -RedirectStandardError ($log + ".err")
$p.Id | Set-Content $pidFile
$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
    if ($p.HasExited) { throw "Agents exited early (code $($p.ExitCode)). See $log.err" }
    if (Test-Health) { Write-Host "Agents are up on port $Port (PID $($p.Id)). Check:  scripts\status.ps1" -ForegroundColor Green; exit 0 }
    Start-Sleep -Seconds 1
}
throw "Agents did not become healthy within $WaitSeconds s. See $log.err"

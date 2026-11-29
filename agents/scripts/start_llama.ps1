<#
.SYNOPSIS
  Start llama.cpp's llama-server with the Qwen3-VL GGUF (text + tool calling + vision) on 127.0.0.1:11435.

.DESCRIPTION
  Uses the existing GGUF files; downloads nothing. --jinja enables native tool calling, --mmproj enables vision.
  Runs in the background (PID in .run\llama.pid, log in .run\llama.log) and waits for /health.
  Safe to run repeatedly: if our llama-server is already up it just reports status.

.EXAMPLE
  .\scripts\start_llama.ps1 -LlamaServer "C:\llama.cpp\llama-server.exe"
  .\scripts\start_llama.ps1 -LlamaServer .\llama-server.exe -GpuLayers 0     # CPU only
#>
param(
    [string]$LlamaServer = $env:LLAMA_SERVER,
    [string]$Model = "",
    [string]$MmProj = "",
    [int]$Port = 11435,
    [int]$Context = 8192,
    [int]$GpuLayers = 99,
    [int]$WaitSeconds = 180
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$run = Join-Path $root ".run"
New-Item -ItemType Directory -Force $run | Out-Null
$pidFile = Join-Path $run "llama.pid"
$logFile = Join-Path $run "llama.log"

function Test-Health {
    try { return (Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 }
    catch { return $false }
}

if (Test-Health) { Write-Host "llama-server already healthy on port $Port."; exit 0 }
if (-not $LlamaServer -or -not (Test-Path $LlamaServer)) {
    throw "llama-server.exe not found. Pass -LlamaServer <path> or set `$env:LLAMA_SERVER."
}
$models = Join-Path $root "models"
if (-not $Model) { $Model = (Get-ChildItem $models -Filter "*Q4_K_M*.gguf" -ErrorAction SilentlyContinue | Where-Object { $_.Name -notmatch "mmproj" } | Select-Object -First 1).FullName }
if (-not $MmProj) { $MmProj = (Get-ChildItem $models -Filter "*mmproj*.gguf" -ErrorAction SilentlyContinue | Select-Object -First 1).FullName }
if (-not $Model -or -not (Test-Path $Model)) { throw "Model GGUF not found in $models. Run scripts\setup_models.ps1 first (or pass -Model)." }
if (-not $MmProj -or -not (Test-Path $MmProj)) { throw "mmproj GGUF not found in $models (needed for vision). Run scripts\setup_models.ps1 (or pass -MmProj)." }

$argsList = @("-m", $Model, "--mmproj", $MmProj, "--host", "127.0.0.1", "--port", $Port, "--jinja",
              "-c", $Context, "-ngl", $GpuLayers)
Write-Host "Starting llama-server ($(Split-Path $Model -Leaf)) on port $Port ..."
$p = Start-Process -FilePath $LlamaServer -ArgumentList $argsList -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $logFile -RedirectStandardError ($logFile + ".err")
$p.Id | Set-Content $pidFile

$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
    if ($p.HasExited) { throw "llama-server exited early (code $($p.ExitCode)). See $logFile.err" }
    if (Test-Health) { Write-Host "llama-server is healthy (PID $($p.Id))." -ForegroundColor Green; exit 0 }
    Start-Sleep -Seconds 2
}
throw "llama-server did not become healthy within $WaitSeconds s. See $logFile.err"

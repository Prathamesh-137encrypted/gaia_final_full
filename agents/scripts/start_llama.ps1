<#
.SYNOPSIS
  Start llama.cpp's llama-server with Qwen3-VL-4B-Instruct GGUF (text + tool calling + vision) on 127.0.0.1:11435.

.DESCRIPTION
  Uses existing local GGUF files (agents\models or the local HuggingFace hub cache); downloads nothing.
  Defaults to -GpuLayers 0 (CPU offload) on 4 GB VRAM hosts so GPU VRAM stays reserved for Hybrid Agent B.
  Pass -GpuLayers 99 on GPUs with ample VRAM. Runs in the background (.run\llama.pid / .run\llama.log).

.EXAMPLE
  .\scripts\start_llama.ps1
  .\scripts\start_llama.ps1 -LlamaServer "C:\llama.cpp\llama-server.exe" -GpuLayers 0
#>
param(
    [string]$LlamaServer = $env:LLAMA_SERVER,
    [string]$Model = "",
    [string]$MmProj = "",
    [int]$Port = 11435,
    [int]$Context = 8192,
    [int]$GpuLayers = 0,
    [string]$Device = "",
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
    $cmd = Get-Command llama-server -ErrorAction SilentlyContinue
    if ($cmd) { $LlamaServer = $cmd.Source }
}
if (-not $LlamaServer -or -not (Test-Path $LlamaServer)) {
    $wingetPkg = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
    $found = Get-ChildItem $wingetPkg -Filter "llama-server.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { $LlamaServer = $found.FullName }
}
if (-not $LlamaServer -or -not (Test-Path $LlamaServer)) {
    throw "llama-server.exe not found. Pass -LlamaServer <path> or set `$env:LLAMA_SERVER."
}

$hfGguf = Join-Path $env:USERPROFILE ".cache\huggingface\hub\models--unsloth--Qwen3-VL-4B-Instruct-GGUF"
$searchRoots = @((Join-Path $root "models"), $hfGguf) | Where-Object { Test-Path $_ }
if (-not $Model) {
    foreach ($dir in $searchRoots) {
        $cand = Get-ChildItem $dir -Filter "*Q4_K_M*.gguf" -Recurse -ErrorAction SilentlyContinue | Where-Object { $_.Name -notmatch "mmproj" } | Select-Object -First 1
        if ($cand) { $Model = $cand.FullName; break }
    }
}
if (-not $MmProj) {
    foreach ($dir in $searchRoots) {
        $cand = Get-ChildItem $dir -Filter "*mmproj*.gguf" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cand) { $MmProj = $cand.FullName; break }
    }
}
if (-not $Model -or -not (Test-Path $Model)) { throw "Model GGUF not found in agents\models or $hfGguf. Pass -Model explicitly." }
if (-not $MmProj -or -not (Test-Path $MmProj)) { throw "mmproj GGUF not found in agents\models or $hfGguf (needed for vision). Pass -MmProj explicitly." }

$argsList = @("-m", $Model, "--mmproj", $MmProj, "--host", "127.0.0.1", "--port", $Port, "--jinja",
              "-c", $Context, "-ngl", $GpuLayers)
if ($Device) {
    $argsList += @("-dev", $Device)
} elseif ($GpuLayers -le 0) {
    $helpTxt = (& $LlamaServer --help 2>&1 | Out-String)
    if ($helpTxt -match "(?m)\s-dev\b|--device\b") {
        $argsList += @("-dev", "none")
        $Device = "none"
    }
}
$devNote = if ($Device) { ", -dev $Device" } else { "" }
Write-Host "Starting llama-server ($(Split-Path $Model -Leaf), -ngl $GpuLayers$devNote) on port $Port ..."
$p = Start-Process -FilePath $LlamaServer -ArgumentList $argsList -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $logFile -RedirectStandardError ($logFile + ".err")
$p.Id | Set-Content $pidFile

$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
    if ($p.HasExited) { $p.WaitForExit(); throw "llama-server exited early (code $($p.ExitCode)). See $logFile.err" }
    if (Test-Health) { Write-Host "llama-server is healthy (PID $($p.Id))." -ForegroundColor Green; exit 0 }
    Start-Sleep -Seconds 2
}
throw "llama-server did not become healthy within $WaitSeconds s. See $logFile.err"

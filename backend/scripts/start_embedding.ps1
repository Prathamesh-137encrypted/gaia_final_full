<#
.SYNOPSIS
  Starts the embedding model that is hosted WITH THE BACKEND (llama.cpp, OpenAI-compatible /v1/embeddings).

  If -Model is omitted, auto-discovers *embeddinggemma*.gguf under backend\models or HuggingFace cache.
  If -LlamaServer is omitted, searches PATH and WinGet ggml.llamacpp package folders.

.EXAMPLE
  .\scripts\start_embedding.ps1
  .\scripts\start_embedding.ps1 -Model C:\models\embeddinggemma-300M-Q8_0.gguf -LlamaServer C:\llama\llama-server.exe

  Then in backend\.env:
    EMBEDDING_PROVIDER=llamacpp
    EMBEDDING_BASE_URL=http://127.0.0.1:11436/v1
    EMBEDDING_MODEL=embeddinggemma-300m          # must equal -Alias below
    EMBEDDING_DIM=768
    EMBEDDING_DOC_PREFIX="title: none | text: "          # EmbeddingGemma task prefixes (quote them: trailing space)
    EMBEDDING_QUERY_PREFIX="task: search result | query: "

  The model never changes silently: every chunk stores the model name that embedded it. If you switch models,
  re-embed everything (UPDATE knowledge_chunks SET embed_status='pending', embedding=NULL).
#>
param(
  [string] $Model = "",
  [string] $LlamaServer = $(if ($env:LLAMA_SERVER) { $env:LLAMA_SERVER } else { "" }),
  [string] $BindHost = "127.0.0.1",
  [int] $Port = 11436,
  [string] $Alias = "embeddinggemma-300m",
  [int] $Ctx = 2048,
  [int] $GpuLayers = 0,
  [string] $Device = "",
  [switch] $Background,
  [int] $WaitSeconds = 60
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$run = Join-Path $root ".run"
New-Item -ItemType Directory -Force $run | Out-Null

if (-not $Model) {
  $searchRoots = @(
    (Join-Path $root "models"),
    (Join-Path $env:USERPROFILE ".cache\huggingface\hub\models--ggml-org--embeddinggemma-300M-GGUF")
  ) | Where-Object { Test-Path $_ }
  foreach ($sr in $searchRoots) {
    $hit = Get-ChildItem -Path $sr -Recurse -File -Filter "*embeddinggemma*Q8_0*.gguf" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $hit) {
      $hit = Get-ChildItem -Path $sr -Recurse -File -Filter "*.gguf" -ErrorAction SilentlyContinue | Select-Object -First 1
    }
    if ($hit) { $Model = $hit.FullName; break }
  }
}
if (-not $Model -or -not (Test-Path $Model)) { throw "EmbeddingGemma model file not found. Pass -Model <path> or cache ggml-org/embeddinggemma-300M-GGUF." }

if (-not $LlamaServer) {
  $cmd = Get-Command "llama-server" -ErrorAction SilentlyContinue
  if ($cmd) {
    $LlamaServer = $cmd.Source
  } else {
    $winget = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
    if (Test-Path $winget) {
      $exeHit = Get-ChildItem -Path $winget -Recurse -File -Filter "llama-server.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
      if ($exeHit) { $LlamaServer = $exeHit.FullName }
    }
  }
}
if (-not $LlamaServer -or -not (Test-Path $LlamaServer)) { throw "llama-server not found. Pass -LlamaServer <path> or set LLAMA_SERVER." }

function Test-EmbedHealth {
  try { return (Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health" -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200 }
  catch { return $false }
}

if ($Background -and (Test-EmbedHealth)) {
  Write-Host "EmbeddingGemma already running on http://${BindHost}:$Port"
  exit 0
}

$serverArgs = @("-m", $Model, "--embeddings", "--embd-normalize", "2", "-ngl", "$GpuLayers", "--alias", $Alias, "-c", "$Ctx", "--host", $BindHost, "--port", "$Port")
if ($Device) {
  $serverArgs += @("-dev", $Device)
} elseif ($GpuLayers -le 0) {
  $helpTxt = (& $LlamaServer --help 2>&1 | Out-String)
  if ($helpTxt -match "(?m)\s-dev\b|--device\b") {
    $serverArgs += @("-dev", "none")
    $Device = "none"
  }
}
$devNote = if ($Device) { ", dev: $Device" } else { "" }
Write-Host "starting embedding server on http://${BindHost}:$Port/v1 (model: $Model, alias: $Alias, ngl: $GpuLayers$devNote)"

if (-not $Background) {
  & $LlamaServer @serverArgs
  exit $LASTEXITCODE
}

$log = Join-Path $run "embedding.log"
$p = Start-Process -FilePath $LlamaServer -ArgumentList $serverArgs -WorkingDirectory $root -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $log -RedirectStandardError ($log + ".err")
$p.Id | Set-Content (Join-Path $run "embedding.pid")
$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
  if ($p.HasExited) { $p.WaitForExit(); throw "Embedding server exited early (code $($p.ExitCode)). See $log.err" }
  if (Test-EmbedHealth) { Write-Host "Embedding server ready on http://${BindHost}:$Port/v1 (PID $($p.Id))." -ForegroundColor Green; exit 0 }
  Start-Sleep -Seconds 1
}
throw "Embedding server did not become healthy within $WaitSeconds s. See $log.err"

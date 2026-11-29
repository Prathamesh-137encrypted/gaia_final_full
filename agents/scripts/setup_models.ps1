<#
.SYNOPSIS
  Download the Qwen3-VL-4B-Instruct GGUF (Q4_K_M) and its vision projector (mmproj) for llama.cpp.

.DESCRIPTION
  Nothing is downloaded unless you run this script. It needs the Hugging Face CLI:
      pip install -U "huggingface_hub[cli]"
  Files go to agents\models\. Quantization and weights are never modified.
  The repository name is a parameter because GGUF repos move; check that it exists and lists a Q4_K_M file and an
  mmproj file. Alternatives: download the two files manually from the model page and put them in agents\models\.

.PARAMETER Repo
  Hugging Face repo that hosts the GGUF files (default: Qwen/Qwen3-VL-4B-Instruct-GGUF; unverified - confirm first).
.PARAMETER Quant
  Quantization pattern to fetch (default Q4_K_M).
.PARAMETER ListOnly
  Print the files in the repo and exit (no download).
#>
param(
    [string]$Repo = "Qwen/Qwen3-VL-4B-Instruct-GGUF",
    [string]$Quant = "Q4_K_M",
    [switch]$ListOnly
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$models = Join-Path $root "models"
New-Item -ItemType Directory -Force $models | Out-Null

$cli = Get-Command huggingface-cli -ErrorAction SilentlyContinue
if (-not $cli) {
    Write-Host "huggingface-cli not found. Install it with:  pip install -U `"huggingface_hub[cli]`"" -ForegroundColor Yellow
    Write-Host "Or download manually into: $models"
    Write-Host "  - the *$Quant*.gguf file of the model"
    Write-Host "  - the matching mmproj*.gguf (vision projector)"
    exit 1
}
if ($ListOnly) {
    python -c "from huggingface_hub import list_repo_files; print('\n'.join(list_repo_files('$Repo')))"
    exit 0
}
Write-Host "Downloading from $Repo ($Quant + mmproj) into $models ..."
huggingface-cli download $Repo --include "*$Quant*.gguf" "*mmproj*.gguf" --local-dir $models
Write-Host ""
Write-Host "Files in ${models}:"
Get-ChildItem $models -Filter *.gguf | ForEach-Object { "{0}  ({1:N1} GB)" -f $_.Name, ($_.Length / 1GB) }
Write-Host ""
Write-Host "Next: scripts\start_llama.ps1 -LlamaServer <path to llama-server.exe>"

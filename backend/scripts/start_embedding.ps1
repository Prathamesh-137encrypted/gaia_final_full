<#
.SYNOPSIS
  Starts the embedding model that is hosted WITH THE BACKEND (llama.cpp, OpenAI-compatible /v1/embeddings).

  This script does NOT download anything. Get the model yourself, for example EmbeddingGemma-300M:
    Hugging Face repo  ggml-org/embeddinggemma-300M-GGUF   (pick a Q8_0 or Q4_0 .gguf file)
  and a llama.cpp release (llama-server.exe): https://github.com/ggml-org/llama.cpp/releases

.EXAMPLE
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
  [Parameter(Mandatory = $true)] [string] $Model,
  [string] $LlamaServer = $(if ($env:LLAMA_SERVER) { $env:LLAMA_SERVER } else { "llama-server" }),
  [int] $Port = 11436,
  [string] $Alias = "embeddinggemma-300m",
  [int] $Ctx = 2048
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path $Model)) { throw "model file not found: $Model" }
$exe = Get-Command $LlamaServer -ErrorAction SilentlyContinue
if (-not $exe -and -not (Test-Path $LlamaServer)) { throw "llama-server not found. Pass -LlamaServer <path> or set LLAMA_SERVER." }

Write-Host "starting embedding server on http://127.0.0.1:$Port/v1 (model alias: $Alias)"
& $LlamaServer -m $Model --embeddings --alias $Alias -c $Ctx --host 127.0.0.1 --port $Port

<#
.SYNOPSIS
  Concise status of the agents service and its dependencies. Never prints keys or connection strings.
#>
param([int]$Port = 8010, [int]$LlamaPort = 11435)
$root = Split-Path -Parent $PSScriptRoot

# service key from .env (kept in memory only)
$key = $env:GAIA_SERVICE_KEY
$envFile = Join-Path $root ".env"
if (-not $key -and (Test-Path $envFile)) {
    $line = Select-String -Path $envFile -Pattern '^\s*GAIA_SERVICE_KEY\s*=\s*(.+)$' | Select-Object -First 1
    if ($line) { $key = $line.Matches[0].Groups[1].Value.Trim() }
}

function Show($name, $ok, $detail = "") {
    $mark = if ($ok) { "OK  " } else { "DOWN" }
    $color = if ($ok) { "Green" } else { "Red" }
    Write-Host ("{0,-22} {1} {2}" -f $name, $mark, $detail) -ForegroundColor $color
}

try { $h = Invoke-RestMethod "http://127.0.0.1:$LlamaPort/health" -TimeoutSec 3; Show "llama.cpp (Qwen)" ($h.status -eq "ok") "port $LlamaPort" }
catch { Show "llama.cpp (Qwen)" $false "port $LlamaPort not responding" }

try { $null = Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 3; Show "Agents service" $true "port $Port" }
catch { Show "Agents service" $false "port $Port not responding"; exit 1 }

if (-not $key) { Write-Host "No GAIA_SERVICE_KEY found; cannot read /capabilities." -ForegroundColor Yellow; exit 0 }
try {
    $c = Invoke-RestMethod "http://127.0.0.1:$Port/capabilities" -Headers @{ Authorization = "Bearer $key" } -TimeoutSec 20
} catch { Write-Host "Could not read /capabilities (wrong key?)" -ForegroundColor Red; exit 1 }

Show "Agent A (farm chat)" $c.agents.agent_a
Show "Agent B (vision)" $c.agents.agent_b
Show "Primary LLM" $c.llm.primary.available "$($c.llm.primary.name) $($c.llm.primary.model)"
Show "Gemini fallback" $c.llm.fallback.available "configured=$($c.llm.fallback.configured) farm-data-allowed=$($c.llm.allow_farm_context_cloud)"
Show "Farm database" $c.farm_db.connected "telemetry_sql=$($c.telemetry_sql) lexical=$($c.lexical_search)"
Show "Semantic search" $c.semantic_search "embeddings available=$($c.embeddings.available) model=$($c.embeddings.model)"
Show "Web / policy search" $c.web_search.available $c.web_search.provider
Show "Weather" $c.weather
Show "Nearby shops" $c.nearby_shops
Show "Translation" $c.translation.available "provider=$($c.translation.provider)"
Write-Host ("Overall: {0}   router mode: {1}" -f $c.status, $c.llm.router_mode)

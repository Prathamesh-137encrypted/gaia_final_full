<#
.SYNOPSIS
  Stop the agents service and (optionally) llama-server that THIS folder started. Only touches processes recorded in
  .run\*.pid whose command line matches what we launched; never kills unrelated processes.
#>
param([switch]$Llama)
$root = Split-Path -Parent $PSScriptRoot
$run = Join-Path $root ".run"

function Stop-Owned($pidFile, $pattern, $label) {
    if (-not (Test-Path $pidFile)) { Write-Host "${label}: not started by this folder."; return }
    $procId = [int](Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $procId" -ErrorAction SilentlyContinue
    if (-not $proc) { Write-Host "${label}: already stopped."; Remove-Item $pidFile -ErrorAction SilentlyContinue; return }
    if ($proc.CommandLine -notmatch $pattern) { Write-Host "${label}: PID $procId is not ours; leaving it alone." -ForegroundColor Yellow; return }
    Stop-Process -Id $procId -Force
    Remove-Item $pidFile -ErrorAction SilentlyContinue
    Write-Host "${label}: stopped (PID $procId)." -ForegroundColor Green
}
Stop-Owned (Join-Path $run "agents.pid") "gaia_agents\.main" "Agents service"
if ($Llama) { Stop-Owned (Join-Path $run "llama.pid") "llama-server|llama\.cpp|--mmproj" "llama-server" }

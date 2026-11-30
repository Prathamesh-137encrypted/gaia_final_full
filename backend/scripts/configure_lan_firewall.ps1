<#
.SYNOPSIS
  Permits inbound TCP port 8000 ONLY on the Windows Private network profile for GAIA Backend LAN access.
  Run from an elevated (Administrator) PowerShell prompt.

.DESCRIPTION
  1. Checks the active Wi-Fi connection profile (optionally sets -SetPrivate to move it from Public to Private).
  2. Creates or updates an inbound Windows Firewall rule allowing TCP 8000 on Profile=Private only.
  3. Does NOT open PostgreSQL (54329), Agentic Engine (8010), Qwen (11435), or EmbeddingGemma (11436).
#>
param(
  [string] $InterfaceAlias = "WiFi",
  [int] $Port = 8000,
  [switch] $SetPrivate
)

$ErrorActionPreference = "Stop"
$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
  [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $isAdmin) {
  throw "Administrator privileges required. Right-click PowerShell -> 'Run as administrator', then re-run this script."
}

$profile = Get-NetConnectionProfile -InterfaceAlias $InterfaceAlias -ErrorAction Stop
Write-Host ("Current profile for {0} ({1}): {2}" -f $profile.InterfaceAlias, $profile.Name, $profile.NetworkCategory)
if ($SetPrivate -and $profile.NetworkCategory -ne "Private") {
  Set-NetConnectionProfile -InterfaceAlias $InterfaceAlias -NetworkCategory Private
  Write-Host "Updated network profile category to Private." -ForegroundColor Green
} elseif ($profile.NetworkCategory -ne "Private") {
  Write-Host "WARNING: Profile category is '$($profile.NetworkCategory)'. Re-run with -SetPrivate on your trusted home/lab Wi-Fi so the Private firewall rule applies." -ForegroundColor Yellow
}

$ruleName = "GAIA Backend LAN (TCP $Port Private)"
$existing = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
if ($existing) {
  Remove-NetFirewallRule -DisplayName $ruleName
}
New-NetFirewallRule `
  -DisplayName $ruleName `
  -Direction Inbound `
  -Action Allow `
  -Protocol TCP `
  -LocalPort $Port `
  -Profile Private | Out-Null

Get-NetFirewallRule -DisplayName $ruleName | Select-Object DisplayName, Enabled, Direction, Action, Profile | Format-Table -AutoSize

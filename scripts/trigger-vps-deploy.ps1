# Dispara deploy na VPS via webhook (Cloudflare Tunnel). Lê .env na raiz do Cortex.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

function Get-DotEnvVar([string]$Name) {
    $path = Join-Path $Root ".env"
    if (-not (Test-Path $path)) { return "" }
    foreach ($line in Get-Content $path) {
        if ($line -match "^\s*#" -or $line -notmatch "=") { continue }
        $k, $v = $line -split "=", 2
        if ($k.Trim() -eq $Name) { return $v.Trim().Trim('"').Trim("'") }
    }
    return ""
}

$url = Get-DotEnvVar "CORTEX_DEPLOY_WEBHOOK_URL"
$secret = Get-DotEnvVar "CORTEX_DEPLOY_WEBHOOK_SECRET"
if (-not $url) { throw "Defina CORTEX_DEPLOY_WEBHOOK_URL no .env (URL do tunel + /deploy)" }
if (-not $secret) { throw "Defina CORTEX_DEPLOY_WEBHOOK_SECRET no .env (mesmo valor da VPS)" }

Write-Host "[trigger] POST $url"
$resp = Invoke-RestMethod -Method Post -Uri $url -Headers @{ Authorization = "Bearer $secret" }
$resp | ConvertTo-Json -Depth 5
if (-not $resp.ok) { exit 1 }
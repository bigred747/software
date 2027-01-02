# Paper Trader — non-destructive Windows 11 install / update
# Never touches %LOCALAPPDATA%\LuxeSchwabBot\vault\
# Never deletes Schwab tokens. Live trading stays LOCKED.
param(
  [string]$Source = $PSScriptRoot,
  [string]$Dest = $(Join-Path $env:USERPROFILE "Documents\Paper Trader"),
  [switch]$SkipFirewall,
  [switch]$SkipPip
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Write-Host "=== Paper Trader install_or_update ===" -ForegroundColor Cyan
Write-Host "Source: $Source"
Write-Host "Dest:   $Dest"
Write-Host "Vault:  $env:LOCALAPPDATA\LuxeSchwabBot\vault  (PROTECTED)"
Write-Host "Live:   LOCKED"
Write-Host ""

# 1) Pre-install vault backup via Python (durable path outside Dest).
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) { $py = Get-Command py -ErrorAction SilentlyContinue }
if ($py) {
  Write-Host "[1/5] Pre-install Schwab vault backup..." -ForegroundColor Yellow
  & $py.Source -c "from paper_trader.schwab_vault import preflight_protect; import json; print(json.dumps(preflight_protect(reason='pre-install'), indent=2))" 2>$null
  if ($LASTEXITCODE -ne 0) {
    # Run from Source tree if Dest not on PYTHONPATH yet.
    Push-Location $Source
    try {
      & $py.Source -c "from paper_trader.schwab_vault import preflight_protect; import json; print(json.dumps(preflight_protect(reason='pre-install'), indent=2))"
    } finally { Pop-Location }
  }
} else {
  Write-Host "Python not on PATH — vault backup deferred until first Launch_Bot.bat" -ForegroundColor Yellow
  New-Item -ItemType Directory -Force -Path (Join-Path $env:LOCALAPPDATA "LuxeSchwabBot\vault\backups") | Out-Null
}

# 2) Ensure destination exists; copy code without clobbering secrets.
Write-Host "[2/5] Syncing code into Dest (secrets excluded)..." -ForegroundColor Yellow
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
$exclude = @(
  ".env", "schwab_tokens.json", "paper_state.json", "learn_state.json",
  "breaker.json", "sizing_prefs.json", "precision_log.jsonl",
  "command_center_pin.json", "command_center_state.json",
  "__pycache__", ".git", ".pytest_cache"
)
# robocopy: /E recurse, /XO newer only optional — use /MIR carefully? NO — never /MIR (deletes).
$xd = @("__pycache__", ".git", ".pytest_cache", "desk_state", "ai_models", "logs", "backups")
$xf = @(".env", "schwab_tokens.json", "paper_state.json", "learn_state.json", "breaker.json", "command_center_pin.json", "command_center_state.json", "sizing_prefs.json", "precision_log.jsonl")
$robolog = Join-Path $env:TEMP "paper-trader-robocopy.log"
$xdArgs = @(); foreach ($d in $xd) { $xdArgs += "/XD"; $xdArgs += $d }
$xfArgs = @(); foreach ($f in $xf) { $xfArgs += "/XF"; $xfArgs += $f }
& robocopy $Source $Dest /E /NFL /NDL /NJH /NJS /nc /ns /np @xdArgs @xfArgs | Out-Null
# robocopy exit 0-7 = success
if ($LASTEXITCODE -ge 8) { throw "robocopy failed with code $LASTEXITCODE (see $robolog)" }
$global:LASTEXITCODE = 0

# Preserve existing .env / tokens if Source had none — already excluded from overwrite when Dest has them.
# If Dest missing .env but Source has placeholders only, still copy template once:
if (-not (Test-Path (Join-Path $Dest ".env")) -and (Test-Path (Join-Path $Source ".env.example"))) {
  Copy-Item (Join-Path $Source ".env.example") (Join-Path $Dest ".env")
}

# 3) Deps
Write-Host "[3/5] Python packages..." -ForegroundColor Yellow
if (-not $SkipPip -and $py) {
  Push-Location $Dest
  try {
    if (Test-Path ".\requirements-command-center.txt") {
      & $py.Source -m pip install -r ".\requirements-command-center.txt" --disable-pip-version-check
    }
  } finally { Pop-Location }
}

# 4) Firewall / Bitdefender helper
Write-Host "[4/5] Firewall / Bitdefender LAN allow..." -ForegroundColor Yellow
if (-not $SkipFirewall) {
  $fw = Join-Path $Dest "Bitdefender-LAN-Allow.ps1"
  if (Test-Path $fw) {
    try {
      powershell -ExecutionPolicy Bypass -File $fw
    } catch {
      Write-Host "Firewall helper note: $($_.Exception.Message)" -ForegroundColor Yellow
    }
  }
}

# 5) Desktop launchers
Write-Host "[5/5] Desktop launchers..." -ForegroundColor Yellow
$desk = [Environment]::GetFolderPath("Desktop")
$launchBat = Join-Path $Dest "Launch_Bot.bat"
if (Test-Path $launchBat -and $desk) {
  Copy-Item $launchBat (Join-Path $desk "Launch Paper Trader.bat") -Force
}
$ccBat = Join-Path $Dest "CommandCenter.bat"
if (Test-Path $ccBat -and $desk) {
  Copy-Item $ccBat (Join-Path $desk "Paper Command Center.bat") -Force
}

Write-Host ""
Write-Host "INSTALL OK · vault untouched · Live LOCKED" -ForegroundColor Green
Write-Host "Desk folder: $Dest"
Write-Host "Next: double-click Launch_Bot.bat  (or Desktop\Launch Paper Trader.bat)"
Write-Host "Doctor:  python launch.py doctor"
Write-Host "iPhone:  run CommandCenter.bat and open the printed Wi-Fi URL"

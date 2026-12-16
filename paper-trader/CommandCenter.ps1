# Paper Trader Command Center launcher (Windows 11)
# Live trading stays LOCKED. Paper control plane only.
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

Write-Host "Paper Trader Command Center — Live LOCKED" -ForegroundColor Cyan
try {
  python -c "import fastapi,uvicorn" | Out-Null
} catch {
  Write-Host "Installing fastapi/uvicorn/qrcode..."
  python -m pip install -r (Join-Path $PSScriptRoot "requirements-command-center.txt")
}
if (-not $env:PAPER_CC_PIN) {
  if (-not (Test-Path (Join-Path $PSScriptRoot "command_center_pin.json"))) {
    $env:PAPER_CC_PIN = "246810"
    Write-Host "First-run PIN = 246810 (set PAPER_CC_PIN to change)"
  }
}
python -m paper_trader.command_center @args

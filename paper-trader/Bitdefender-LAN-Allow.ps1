# Bitdefender Firewall — allow iPhone Wi-Fi + Schwab streams for Paper Trader.
# Run in elevated PowerShell if Bitdefender defers to Windows Firewall.
# Live trading stays LOCKED — this only opens LAN Command Center + outbound HTTPS.

param(
  [int]$CommandCenterPort = 8787,
  [string]$PythonExe = ""
)

Write-Host "=== Paper Trader · Bitdefender / Windows Firewall helper ===" -ForegroundColor Cyan
Write-Host "Desk stays on 127.0.0.1:8765 (localhost only)."
Write-Host "Command Center LAN port: $CommandCenterPort"
Write-Host "Live trading: LOCKED"
Write-Host ""

$steps = @"
Bitdefender (UI) — quick allow:
1. Open Bitdefender → Protection → Firewall.
2. Settings → Rules → Add rule.
3. Application: python.exe (and CommandCenter.bat if listed).
4. Allow Inbound TCP Local Port $CommandCenterPort on Private / Wi-Fi networks.
5. Allow Outbound HTTPS (443) to api.schwabapi.com and schwab OAuth hosts (for Shadow read path).
6. Do NOT expose desk port 8765 to LAN — leave it localhost-only.

Windows Firewall fallback (Admin PowerShell):
  New-NetFirewallRule -DisplayName 'Paper Trader Command Center LAN' -Direction Inbound -Protocol TCP -LocalPort $CommandCenterPort -Action Allow -Profile Private
  New-NetFirewallRule -DisplayName 'Paper Trader Schwab HTTPS' -Direction Outbound -Protocol TCP -RemotePort 443 -Action Allow -Program (Get-Command python).Source -Profile Any

iPhone: same Wi-Fi as PC → open the printed http://LAN_IP:$CommandCenterPort/ URL → Safari Share → Add to Home Screen.
Optional cellular: Tailscale on PC + iPhone, then use the Tailscale IP instead of LAN IP.
"@

Write-Host $steps

try {
  $existing = Get-NetFirewallRule -DisplayName "Paper Trader Command Center LAN" -ErrorAction SilentlyContinue
  if (-not $existing) {
    New-NetFirewallRule -DisplayName "Paper Trader Command Center LAN" `
      -Direction Inbound -Protocol TCP -LocalPort $CommandCenterPort `
      -Action Allow -Profile Private -ErrorAction Stop | Out-Null
    Write-Host "Created Windows Firewall inbound allow for TCP $CommandCenterPort (Private)." -ForegroundColor Green
  } else {
    Write-Host "Windows Firewall rule already present." -ForegroundColor Yellow
  }
} catch {
  Write-Host "Could not write Windows Firewall rule (need Admin, or Bitdefender owns the stack)." -ForegroundColor Yellow
  Write-Host $_.Exception.Message
}

Write-Host ""
Write-Host "Done. Re-run CommandCenter.bat and use the printed iPhone URL."

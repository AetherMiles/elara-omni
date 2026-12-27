param(
  [int]$HttpPort = 8765,
  [int]$UdpPort = 8769,
  [string]$PythonPath = ""
)

$ErrorActionPreference = "Stop"

$currentPrincipal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $currentPrincipal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  $argsList = @(
    "-NoProfile",
    "-ExecutionPolicy", "Bypass",
    "-File", "`"$PSCommandPath`"",
    "-HttpPort", $HttpPort,
    "-UdpPort", $UdpPort
  )
  if ($PythonPath) {
    $argsList += @("-PythonPath", "`"$PythonPath`"")
  }
  Start-Process powershell.exe -Verb RunAs -ArgumentList $argsList
  exit 0
}

Write-Host "=== ELARA Omni LAN Firewall Helper ===" -ForegroundColor Cyan

netsh advfirewall firewall delete rule name="ELARA Omni TCP $HttpPort (LAN)" | Out-Null
netsh advfirewall firewall add rule name="ELARA Omni TCP $HttpPort (LAN)" dir=in action=allow protocol=TCP localport=$HttpPort profile=any enable=yes | Out-Null

netsh advfirewall firewall delete rule name="ELARA Omni UDP $UdpPort (Discovery)" | Out-Null
netsh advfirewall firewall add rule name="ELARA Omni UDP $UdpPort (Discovery)" dir=in action=allow protocol=UDP localport=$UdpPort profile=any enable=yes | Out-Null

if ($PythonPath -and (Test-Path $PythonPath)) {
  netsh advfirewall firewall delete rule name="ELARA Omni Python Host" | Out-Null
  netsh advfirewall firewall add rule name="ELARA Omni Python Host" dir=in action=allow program="$PythonPath" profile=any enable=yes | Out-Null
  Write-Host "[OK] Allowed program: $PythonPath" -ForegroundColor Green
}

Write-Host "[OK] Allowed inbound TCP $HttpPort & UDP $UdpPort (Private + Public + Domain)." -ForegroundColor Green
Write-Host "Phone on the same Wi-Fi / hotspot can now connect directly!" -ForegroundColor Green
Start-Sleep -Seconds 2

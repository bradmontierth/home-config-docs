# Admin PowerShell. on = fixed address on the Ethernet port, no gateway (internet stays on Wi-Fi). off = back to automatic.
param([ValidateSet('on','off')][string]$Mode = 'on')
$a = @(Get-NetAdapter | Where-Object { $_.Status -eq 'Up' -and $_.MediaType -eq '802.3' -and $_.InterfaceDescription -notmatch 'Virtual|Hyper-V|WireGuard|Tailscale|TAP|NDIS|Bluetooth|Wi-?Fi|Wireless' })
if ($a.Count -ne 1) { Write-Host "Expected one connected Ethernet port, found $($a.Count). Check the cable."; Get-NetAdapter | Format-Table Name,Status,InterfaceDescription; exit 1 }
$n = $a[0].Name
if ($Mode -eq 'on') {
  netsh interface ipv4 set address name="$n" static 192.168.10.250 255.255.255.0
  netsh interface ipv4 set dnsservers name="$n" static none
  Start-Sleep 4
} else {
  netsh interface ipv4 set address name="$n" dhcp
  netsh interface ipv4 set dnsservers name="$n" dhcp
  Start-Sleep 4
}
foreach ($t in '192.168.10.1','192.168.10.217','1.1.1.1') { "{0,-16} {1}" -f $t, $(if (Test-Connection $t -Count 1 -Quiet) {'answers'} else {'NO ANSWER'}) }

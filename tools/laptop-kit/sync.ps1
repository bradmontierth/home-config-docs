# Refresh this folder from the beelink. Runs daily; does nothing when away from home.
$d = "$HOME\home-recovery"; $k = "$HOME\.ssh\home_recovery"
$o = @('-i',$k,'-o','BatchMode=yes','-o','ConnectTimeout=6','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=accept-new')
ssh @o pi@192.168.10.217 'bash /home/pi/home_config/tools/laptop-kit/build.sh' | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host 'Beelink not reachable; kept the current copy.'; exit 0 }
scp @o -q -r 'pi@192.168.10.217:/home/pi/recovery-kit/*' "$d\"
if ($LASTEXITCODE -eq 0) { Write-Host "Kit updated: $(Get-Content "$d\UPDATED.txt")" } else { Write-Host 'Copy failed.' }

# One-time setup, normal PowerShell, at home:  irm http://192.168.10.217:8813/laptop.txt | iex
$d = "$HOME\home-recovery"; $k = "$HOME\.ssh\home_recovery"
New-Item -ItemType Directory -Force $d, "$HOME\.ssh" | Out-Null
if (-not (Test-Path $k)) { cmd /c "ssh-keygen -q -t ed25519 -N `"`" -C laptop-recovery -f `"$k`"" }
if (-not (Test-Path "$k.pub")) { Write-Host 'Could not make a key. Tell Claude.'; return }
Write-Host 'Enter the beelink password for pi when asked (one time only).'
Get-Content "$k.pub" | ssh -o StrictHostKeyChecking=accept-new pi@192.168.10.217 'bash /home/pi/home_config/tools/laptop-kit/enroll.sh'
if ($LASTEXITCODE -ne 0) { Write-Host 'Could not register with the beelink. Tell Claude.'; return }
Invoke-WebRequest -UseBasicParsing http://192.168.10.217:8813/laptop-sync.txt -OutFile "$d\sync.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "$d\sync.ps1"
$act = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$d\sync.ps1`""
$set = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
try { Register-ScheduledTask -TaskName 'Home recovery kit sync' -Action $act -Trigger (New-ScheduledTaskTrigger -Daily -At 6pm) -Settings $set -Force -ErrorAction Stop | Out-Null; Write-Host 'Daily sync on.' } catch { Write-Host "Daily sync not set: $($_.Exception.Message)" }
if (Get-Command claude -ErrorAction SilentlyContinue) { Write-Host "Claude Code: $(claude --version)" } else { Write-Host 'Claude Code is NOT installed. Run: irm https://claude.ai/install.ps1 | iex   then: claude   and sign in.' }
Write-Host 'DONE - tell Claude'

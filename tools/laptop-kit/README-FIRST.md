# Home network recovery kit (laptop)

You are Claude on Brad's Windows laptop, normally inside WSL (folder `~/home-recovery`). The house network or internet is probably broken. The laptop normally has internet through
Brad's phone hotspot (Wi-Fi) and reaches the house by Ethernet into a FREE port on the 24-port basement switch (ports 9-23).
Brad may be stressed: short steps, one at a time. Read `gateway-recovery-guide.md`, then `opnsense-migration-plan.md` if needed.
Those guides were written for the beelink: ignore their `/home/pi/...` helper paths here and use the commands below.

## Connect (run from this folder)
1. Internet: Wi-Fi on the phone hotspot. Turn off WireGuard/VPN on phone and laptop.
2. Ethernet into the switch, then `./house-cable.sh on` and click Yes on the Windows prompt.
   Without WSL: ADMIN PowerShell, `powershell -ExecutionPolicy Bypass -File .\house-cable.ps1 on`.
   It gives the Ethernet port 192.168.10.250 with NO gateway, so internet stays on the hotspot. Afterwards run it with `off`.
   WSL goes out through Windows, so it uses both connections. If WSL cannot connect but Windows can: `wsl.exe --shutdown`, reopen.
3. `ssh -F ssh_config gateway` = OPNsense (root; shell is csh, so use `ssh -F ssh_config gateway /bin/sh -s` for scripts)
   `ssh -F ssh_config beelink` = home server (pi). Everything else is documented there in `/home/pi/home_config`.
Direct to the M1 (switch dead): move the cable from the M1's UNTAPED port into the laptop. Same address, same commands.

## If SSH to the gateway fails
Ping 192.168.10.1 and check `arp -a`: MAC 38-05-25 = the M1, 78-45-58 = the old UDM. If it is dead, use a monitor and keyboard on the M1:
log in as root (password is in Brad's password manager), menu option 8 is a shell, 13 restores an earlier configuration.
Last resort is the rollback to the UDM in the guide.

In WSL `arp -a` only shows WSL itself: use `arp.exe -a`.

## Rules
Every firewall change must undo itself after 5 minutes unless confirmed (see the guide). Never run the M1 and UDM at the same time.
Never print secrets.

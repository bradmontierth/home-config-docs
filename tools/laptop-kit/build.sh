#!/bin/bash
# Assemble /home/pi/recovery-kit for the laptop. No passwords, keys or VPN secrets go in here.
set -e; S=/home/pi/home_config; D=/home/pi/recovery-kit; mkdir -p $D
cp $S/tools/laptop-kit/{ssh_config,house-cable.ps1,sync.ps1,house-cable.sh,sync.sh} $D/; cp $S/tools/laptop-kit/README-FIRST.md $D/CLAUDE.md
cp $S/{gateway-recovery-guide,opnsense-migration-plan,udm-flash-guide}.md $D/
{ awk '$1=="192.168.10.1"' /home/pi/cecret_lake/opnsense/known_hosts; sed "s/^/192.168.10.217 /;s/ [^ ]*$//" /etc/ssh/ssh_host_ed25519_key.pub; } > $D/known_hosts
date '+%F %T' > $D/UPDATED.txt

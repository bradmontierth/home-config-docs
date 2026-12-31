#!/bin/bash
# WSL: refresh this folder from the beelink. Away from home it changes nothing. "--daily" = skip if refreshed in the last 20 h.
D=~/home-recovery
if [ "$1" = --daily ]; then [ -z "$(find $D/UPDATED.txt -mmin -1200 2>/dev/null)" ] || exit 0; fi
O=(-i ~/.ssh/home_recovery -o BatchMode=yes -o ConnectTimeout=6 -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new)
ssh -n "${O[@]}" pi@192.168.10.217 'bash /home/pi/home_config/tools/laptop-kit/build.sh' >/dev/null 2>&1 || { echo "Beelink not reachable; kept the current copy."; exit 1; }
scp "${O[@]}" -q -r 'pi@192.168.10.217:/home/pi/recovery-kit/*' $D/ </dev/null && chmod +x $D/*.sh && echo "Kit updated: $(cat $D/UPDATED.txt)" || { echo "Copy failed."; exit 1; }

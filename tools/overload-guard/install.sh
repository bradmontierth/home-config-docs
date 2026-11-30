#!/bin/sh
# Installs the root overload guard on the beelink. Run with sudo.
set -e
cp /home/pi/home_config/tools/overload-guard/overload-guard.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now overload-guard.service
sleep 20
systemctl --no-pager status overload-guard.service | head -8
cat /run/overload-guard/status.json; echo

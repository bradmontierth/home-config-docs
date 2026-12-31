#!/bin/bash
# WSL: ./house-cable.sh on|off   Runs house-cable.ps1 as Windows admin (click Yes on the Windows prompt).
M=${1:-on}; [[ $M = on || $M = off ]] || { echo "usage: $0 on|off"; exit 1; }
PS=$(command -v powershell.exe || echo /mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe)
W=$(cd /mnt/c && "$PS" -NoProfile -Command '$env:USERPROFILE' </dev/null | tr -d '\r'); [ -n "$W" ] || { echo "Cannot reach Windows PowerShell from WSL."; exit 1; }
cp "$(dirname "$0")/house-cable.ps1" "$(wslpath "$W")/house-cable.ps1" || exit 1
cd /mnt/c && "$PS" -NoProfile -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoExit -NoProfile -ExecutionPolicy Bypass -File \"$W\\house-cable.ps1\" $M'" </dev/null \
  && echo "Click Yes on the Windows prompt; results show in the blue window."

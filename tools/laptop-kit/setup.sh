#!/bin/bash
# One-time setup, in WSL, at home:  curl -fsS http://192.168.10.217:8813/laptop-wsl.txt | bash
main() {
  local D=~/home-recovery K=~/.ssh/home_recovery B=http://192.168.10.217:8813 c
  for c in ssh scp ssh-keygen curl; do command -v $c >/dev/null || { echo "Missing $c. Run: sudo apt install -y openssh-client curl"; return 1; }; done
  mkdir -p $D ~/.ssh; chmod 700 ~/.ssh
  [ -f $K ] || ssh-keygen -q -t ed25519 -N '' -C laptop-recovery -f $K </dev/null || return 1
  echo "Enter the beelink password for pi if asked (one time only)."
  ssh -o StrictHostKeyChecking=accept-new pi@192.168.10.217 'bash /home/pi/home_config/tools/laptop-kit/enroll.sh' < $K.pub || { echo "Could not register with the beelink. Tell Claude."; return 1; }
  curl -fsS $B/laptop-sync-wsl.txt -o $D/sync.sh && bash $D/sync.sh || { echo "First copy failed. Tell Claude."; return 1; }
  local L='[ -f ~/home-recovery/sync.sh ] && (bash ~/home-recovery/sync.sh --daily >/dev/null 2>&1 &) # home recovery kit'
  for c in ~/.bashrc ~/.zshrc; do [ -f $c ] && { grep -qF '# home recovery kit' $c || printf '\n%s\n' "$L" >> $c; }; done
  echo "Refreshes once a day when you open WSL at home."
  ssh -n -F $D/ssh_config -o BatchMode=yes beelink true && echo "Beelink login works."
  command -v claude >/dev/null && echo "Claude Code: $(claude --version </dev/null)" || echo "Claude Code not found in WSL. Run: curl -fsSL https://claude.ai/install.sh | bash   then: claude   and sign in."
  echo "DONE - tell Claude"
}
main

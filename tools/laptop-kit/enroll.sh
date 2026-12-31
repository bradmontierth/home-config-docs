#!/bin/bash
# stdin: the laptop's public key. Lets it log in here; the gateway side is added by hand (see gateway-recovery-guide.md).
K=$(tr -d '\r' | head -1); [[ $K =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+\ laptop-recovery$ ]] || { echo "unexpected key"; exit 1; }
grep -qF "$K" ~/.ssh/authorized_keys || echo "$K" >> ~/.ssh/authorized_keys
echo "$K" > /home/pi/opnsense-migration/laptop_key.pub; echo "registered"

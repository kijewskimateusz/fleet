#!/bin/bash
# Called only in the disposable lab container. Use the container's trusted host key.
set -euo pipefail
test -e /etc/fleet-container-test
cd /home/worker
sudo -u worker mkdir -m 700 .ssh
sudo -u worker ssh-keygen -q -t ed25519 -N '' -f .ssh/id_ed25519
cp .ssh/id_ed25519.pub .ssh/authorized_keys
printf '127.0.0.1 %s\n' "$(cat /etc/ssh/ssh_host_ed25519_key.pub)" > .ssh/known_hosts
chown -R worker:worker .ssh
sudo -u worker -H ssh -o StrictHostKeyChecking=yes -o BatchMode=yes worker@127.0.0.1 id -un
# Mosh needs a UTF-8 PTY even for a short noninteractive test.
sudo -u worker -H env LANG=C.UTF-8 TERM=xterm timeout 25 script -qec \
    "stty rows 24 cols 80; mosh -p 60000:60009 worker@127.0.0.1 -- sh -c 'touch /home/worker/mosh-ok; sleep 1'" /dev/null
test -f mosh-ok
echo "Mosh session OK"

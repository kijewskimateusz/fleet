#!/bin/bash
# Only the standalone script is copied to the fresh VM substitute.
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
work=$(mktemp -d)
box=
cleanup_local_lab() {
    if [[ -n "$box" ]]; then docker rm -f "$box" >/dev/null; fi
    rm -rf "$work"
}
trap cleanup_local_lab EXIT
export FLEET_HOME="$work/state"
.venv/bin/python tests/fixture.py "$work"
revision=$(git -C "$work/src" rev-parse HEAD)
echo '# unpushed test' >> "$work/src/roles/tmux/files/tmux.conf"
GIT_ALLOW_PROTOCOL=file "$work/src/fleet" installer
docker build --quiet -t fleet-lab:local --build-arg ADMIN=vmadmin \
    --build-arg IMAGE=ubuntu:24.04 tests/lab
box=$(docker run --rm -d -p 127.0.0.1::22 fleet-lab:local)
port=$(docker port "$box" 22/tcp | cut -d: -f2)
ssh-keygen -q -t ed25519 -N '' -f "$work/key"
docker exec -i "$box" sh -ec 'cat >/home/vmadmin/.ssh/authorized_keys; chown -R vmadmin:vmadmin /home/vmadmin/.ssh' < "$work/key.pub"
for attempt in {1..30}; do
    if docker exec "$box" test -s /etc/ssh/ssh_host_ed25519_key.pub; then break; fi
    sleep 1
done
printf '[127.0.0.1]:%s %s\n' "$port" "$(docker exec "$box" cat /etc/ssh/ssh_host_ed25519_key.pub)" > "$work/known_hosts"
opts=(-F /dev/null -o "Port=$port" -o BatchMode=yes -o StrictHostKeyChecking=yes
      -o "UserKnownHostsFile=$work/known_hosts" -o IdentitiesOnly=yes -i "$work/key")
scp "${opts[@]}" "$FLEET_HOME/bundles/fleet.sh" vmadmin@127.0.0.1:
ssh "${opts[@]}" vmadmin@127.0.0.1 'set -e
    bash fleet.sh local-01 --profile worker --scope lab --non-interactive --plan
    test ! -e .local/bin/fleet
    test ! -e .local/share/fleet/local/machine.yml
    if id worker 2>/dev/null; then exit 1; fi'
# Exercise curl | bash over SSH without giving the container GitHub credentials.
printf 'lab\nlocal-01\nshell\n\nn\ny\n' | ssh -tt "${opts[@]}" vmadmin@127.0.0.1 \
    'set -o pipefail; curl -fsS "file://$HOME/fleet.sh" | bash -s -- --profile worker'
ssh "${opts[@]}" vmadmin@127.0.0.1 'set -e
    test -f .local/share/fleet/local/machine.yml
    test -x .local/bin/fleet
    test ! -e .local/share/fleet/inventories
    test ! -e /usr/bin/tailscale
    if id provision 2>/dev/null; then exit 1; fi
    sudo -iu worker codex --version
    sudo -iu worker test -f /home/worker/.tmux.conf'
docker exec "$box" cat /home/worker/.tmux.conf | cmp - roles/tmux/files/tmux.conf
docker exec "$box" grep -q "$revision" /home/worker/.fleet-preferences.json
# No installer, project checkout, SSH connection, TTY or controller inventory.
docker exec "$box" rm /home/vmadmin/fleet.sh
local_fleet() {
    docker exec -u vmadmin -w / "$box" /home/vmadmin/.local/bin/fleet "$@"
}
local_fleet --version | grep -q "$revision"
local_fleet profiles | grep -q '^workstation '
local_fleet profile | grep -q '^profile: worker$'
local_fleet apply | tee "$work/repeat"
grep -Eq 'local-01 +:.*changed=0 +unreachable=0 +failed=0' "$work/repeat"
local_fleet install gh
docker exec "$box" sudo -iu worker gh --version
local_fleet profile | grep -q 'gh'
local_fleet sync --installed --check
local_fleet update --installed --check --tool gh
local_fleet doctor
echo 'PASS portable worker installation'

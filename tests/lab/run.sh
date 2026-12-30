#!/bin/bash
# Real SSH to a disposable, loopback-only container. No host configuration mounted.
set -euo pipefail
cd "$(dirname "$0")/../.."
export PATH="$PWD/.venv/bin:$PATH"
case "${1:-debian}" in
  debian) image=debian:trixie-slim ;;
  ubuntu) image=ubuntu:24.04 ;;
  *) exit 2 ;;
esac
umask 077
work=$(mktemp -d)
container=
cleanup_lab() {
    if [[ -n "$container" ]]; then docker rm -f "$container" >/dev/null; fi
    rm -rf "$work"
}
trap cleanup_lab EXIT
docker build --quiet --build-arg IMAGE="$image" -t "fleet-lab:${1:-debian}" tests/lab
ssh-keygen -q -t ed25519 -N '' -f "$work/key"
container=$(docker run --rm -d -p 127.0.0.1::22 "fleet-lab:${1:-debian}")
port=$(docker port "$container" 22/tcp | cut -d: -f2)
docker exec -i "$container" sh -ec 'cat >/home/provision/.ssh/authorized_keys; chown -R provision:provision /home/provision/.ssh' < "$work/key.pub"
for attempt in {1..30}; do
    if docker exec "$container" test -s /etc/ssh/ssh_host_ed25519_key.pub; then break; fi
    sleep 1
done
printf '[127.0.0.1]:%s %s\n' "$port" "$(docker exec "$container" cat /etc/ssh/ssh_host_ed25519_key.pub)" > "$work/known_hosts"
python tests/fixture.py "$work"
export GIT_ALLOW_PROTOCOL=file GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export FLEET_HOME="$work/state"
inventory="$FLEET_HOME/inventories/lab"
mkdir -p "$inventory"
cp -R inventories/example/. "$inventory/"
cat > "$inventory/host_vars/lab-01.yml" <<EOF
ansible_host: 127.0.0.1
ansible_port: $port
ansible_ssh_private_key_file: "$work/key"
ansible_ssh_common_args: "-F /dev/null -o IdentitiesOnly=yes -o UserKnownHostsFile=$work/known_hosts"
fleet_container_test: true
fleet_node_id: fixture
extra_roles: [shell${FLEET_LAB_EXTRA:-}]
disabled_roles: [${FLEET_LAB_DISABLE-devbox}]
EOF
lab_play() {
    "$work/src/fleet" "$1" --scope lab lab-01 "${@:2}"
}
lab_git() { git -C "$work/src" "$@"; }
printf 'put %s /home/provision/transfer-test\n' "$work/key.pub" | sftp -b - -F /dev/null -P "$port" \
    -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$work/known_hosts" -i "$work/key" provision@127.0.0.1
docker exec "$container" test -s /home/provision/transfer-test
lab_play apply --check
lab_play apply
docker exec "$container" sudo -iu worker codex --version
docker exec "$container" sudo -iu worker zsh -ic 'command -v mosh-server'
docker cp tests/lab/mosh.sh "$container:/root/test-mosh.sh"
docker exec "$container" bash /root/test-mosh.sh >"$work/mosh.log" || { tail -10 "$work/mosh.log"; exit 1; }
grep -a "Mosh session OK" "$work/mosh.log"
docker restart "$container" >/dev/null
new_port=$(docker port "$container" 22/tcp | cut -d: -f2)
sed -i.bak "s/:$port /:$new_port /" "$work/known_hosts"
sed -i.bak "s/ansible_port: $port/ansible_port: $new_port/" "$inventory/host_vars/lab-01.yml"
for attempt in {1..30}; do
    if ssh -F /dev/null -p "$new_port" -o StrictHostKeyChecking=yes -o BatchMode=yes \
        -o UserKnownHostsFile="$work/known_hosts" -i "$work/key" provision@127.0.0.1 true; then break; fi
    sleep 1
done
lab_play apply | tee "$work/repeat"
grep -Eq 'changed=0 +unreachable=0 +failed=0' "$work/repeat"
lab_play doctor
lab_play update --check
docker exec "$container" rm /home/worker/.tmux.conf
lab_play apply | tee "$work/repair"
grep -Eq 'changed=1 +unreachable=0 +failed=0' "$work/repair"
docker exec "$container" test -f /home/worker/.tmux.conf
lab_file() { docker exec "$container" cat "/home/worker/$1"; }
lab_file .fleet-preferences.json | grep -q "$(lab_git rev-parse HEAD)"
echo '# published preference' >> "$work/src/roles/tmux/files/tmux.conf"
lab_git commit -am "Change tmux"
lab_play sync | tee "$work/unpushed"
grep -Eq 'changed=0 +unreachable=0 +failed=0' "$work/unpushed"
lab_git push origin master
echo '# private edit' >> "$work/src/roles/tmux/files/tmux.conf"
lab_play status | tee "$work/status"
grep -q 'update available' "$work/status"
lab_play sync --check
lab_file .tmux.conf | cmp - roles/tmux/files/tmux.conf
docker exec "$container" sudo -iu worker sh -c 'echo "# private zsh" >> ~/.zshrc'
lab_play sync --tool tmux
lab_file .zshrc | grep -q 'private zsh'
lab_file .tmux.conf | grep -q 'published preference'
docker exec -u worker "$container" sed -i '$d' /home/worker/.zshrc
"$work/src/fleet" sync --all
lab_file .tmux.conf | grep -q 'published preference'
if lab_file .tmux.conf | grep -q 'private edit'; then exit 1; fi
lab_file .fleet-preferences.json | grep -q "$(lab_git rev-parse HEAD)"
docker exec "$container" sudo -iu worker sh -c 'echo "# local edit" >> ~/.tmux.conf'
if lab_play sync >"$work/conflict" 2>&1; then exit 1; fi
grep -q 'Local files protected' "$work/conflict"
lab_file .tmux.conf | grep -q 'local edit'
if docker exec "$container" sudo -iu worker sudo -n true; then exit 1; fi
docker exec "$container" sh -ec 'test ! -e /home/worker/.databrickscfg && test ! -e /home/worker/dotfiles'
docker exec "$container" sudo -iu worker ln -s /tmp /home/worker/.config
lab_play apply --tool tmux --check
docker exec "$container" sudo -iu worker ln -sf /tmp/unknown /home/worker/.tmux.conf
if lab_play apply --tool tmux >"$work/invalid" 2>&1; then exit 1; fi
grep -q 'Check ownership and links first' "$work/invalid"
echo "PASS $image"

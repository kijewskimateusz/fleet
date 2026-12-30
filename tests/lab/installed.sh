#!/bin/bash
# A standalone user, a disposable Git remote and no mounted directories.
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
work=$(mktemp -d)
box=
cleanup_installed_lab() {
    if [[ -n "$box" ]]; then docker rm -f "$box" >/dev/null; fi
    rm -rf "$work"
}
trap cleanup_installed_lab EXIT
export FLEET_HOME="$work/state" GIT_ALLOW_PROTOCOL=file GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
.venv/bin/python tests/fixture.py "$work"
lab_git() { git -C "$work/src" "$@"; }
old=$(lab_git rev-parse HEAD)
"$work/src/fleet" installer --full
docker build --quiet -t fleet-lab:installed --build-arg ADMIN=vmadmin tests/lab
box=$(docker run --rm -d fleet-lab:installed)
admin() { docker exec -u vmadmin -w / -e GIT_ALLOW_PROTOCOL=file "$box" "$@"; }
cli() { admin /home/vmadmin/.local/bin/fleet "$@"; }
docker cp "$FLEET_HOME/bundles/fleet.sh" "$box:/tmp/install.sh"
docker exec "$box" chown vmadmin:vmadmin /tmp/install.sh
# A pyenv shim without uv for the active version must trigger the same
# pinned fallback as a machine without uv.
admin bash -ec 'mkdir -p "$HOME/shims"; printf "#!/bin/sh\nexit 127\n" > "$HOME/shims/uv"; chmod +x "$HOME/shims/uv"; PATH="$HOME/shims:$PATH" bash /tmp/install.sh --install-only'
admin rm /tmp/install.sh
cli --version | grep -q "$old"
cli init --profile minimal --scope lab --name vm-01 --with tmux --non-interactive --no-apply
cli apply
cli install bat fzf
admin batcat --version
admin fzf --version
cli apply | tee "$work/repeat"
grep -Eq 'changed=0 +unreachable=0 +failed=0' "$work/repeat"
if admin id worker 2>/dev/null; then exit 1; fi
cli profile > "$work/profile"
grep -q bat "$work/profile"
grep -q fzf "$work/profile"

# Simulate a newly published version. No GitHub credentials or actual push.
echo '# approved' >> "$work/src/roles/tmux/files/tmux.conf"
lab_git commit -am "Update shared preferences"
lab_git push origin master
revision=$(lab_git rev-parse HEAD)
echo '# private edit' >> "$work/src/roles/tmux/files/tmux.conf"
docker cp "$work/origin.git" "$box:/home/vmadmin/origin.git"
docker exec "$box" chown -R vmadmin:vmadmin /home/vmadmin/origin.git
cli source /home/vmadmin/origin.git
cli status | tee "$work/status"
grep -q 'update available' "$work/status"
cli sync --check
admin cat /home/vmadmin/.tmux.conf | cmp - roles/tmux/files/tmux.conf
cli sync
admin grep -q approved /home/vmadmin/.tmux.conf
if admin grep -q 'private edit' /home/vmadmin/.tmux.conf; then exit 1; fi
cli update --tool tmux
cli upgrade
cli --version | grep -q "$revision"
cli profile | cmp - "$work/profile"
cli upgrade | grep -q 'up to date'
admin mv /home/vmadmin/origin.git /home/vmadmin/disconnected
if cli sync >"$work/offline" 2>&1; then exit 1; fi
grep -q 'No local fallback' "$work/offline"
cli sync --installed | tee "$work/installed"
grep -Eq 'changed=0 +unreachable=0 +failed=0' "$work/installed"
echo 'PASS persistent full CLI'

#!/bin/bash
# Called only from the platform script, in a root-owned unpacked bundle.
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")"
[[ $EUID -eq 0 ]] || { echo "Run the platform bootstrap as root" >&2; exit 1; }
host=$(sed -n '1p' identity)
tag=$(sed -n '2p' identity)
[[ $host =~ ^[a-z][a-z0-9-]{0,62}$ && $tag =~ ^tag:[a-z][a-z0-9-]*$ ]] || exit 2
key=/var/run/fleet/tailscale.key

node_state() {
    local status
    status=$(tailscale status --json) || [[ -n "$status" ]] || return 1
    printf '%s' "$status" | python3 -c '
import json,sys
j=json.load(sys.stdin)
node=j.get("Self") or {}
state=j["BackendState"]
if state=="Running":
    if (node.get("DNSName","").split(".")[0] != sys.argv[1]
        or sys.argv[2] not in (node.get("Tags") or []) or not node.get("ID")):
        sys.exit("Unexpected Tailscale identity or missing tag. Check the admin console.")
    print("Running",node["ID"])
else:
    print(state)' "$host" "$tag"
}

state=$(node_state)
case "$state" in
    "Running "*) printf '%s\n' "$state"; exit 0 ;;
    NeedsLogin|NoState) ;;
    *) echo "Refusing to replace existing Tailscale state ($state)" >&2; exit 1 ;;
esac
if [[ ${1:-} == --prompt && ! -e $key && ! -L $key ]]; then
    if [[ ! -e /var/run/fleet ]]; then mkdir -m 700 /var/run/fleet; fi
    [[ ! -L /var/run/fleet && -d /var/run/fleet && -O /var/run/fleet ]] || exit 1
    python3 -c 'import os,sys; sys.exit(bool(os.stat("/var/run/fleet").st_mode & 0o077))'
    read -r -s -p "One-off Tailscale key for $tag: " authkey </dev/tty
    printf '\n' >&2
    [[ -n $authkey ]] || exit 1
    trap 'rm -f "$key"' EXIT
    (set -C; printf '%s' "$authkey" > "$key")
    unset authkey
fi
[[ -s $key && ! -L $key && -O $key && ! -L /var/run/fleet && -O /var/run/fleet ]] ||
    { echo "Missing private bootstrap key file" >&2; exit 1; }
python3 - "$key" <<'PY'
import os,sys,stat
for p in (sys.argv[1], os.path.dirname(sys.argv[1])):
    s=os.stat(p)
    if s.st_uid or s.st_mode & 0o077:
        sys.exit("Bootstrap key and directory must be root-only")
if not stat.S_ISREG(os.stat(sys.argv[1]).st_mode):
    sys.exit("Expected a regular key file")
PY
trap 'rm -f "$key"' EXIT
tailscale up --auth-key="file:$key" --hostname="$host" --ssh \
    --accept-routes=false --accept-dns=false --timeout=60s
state=$(node_state)
[[ "$state" == "Running "* ]] || { echo "Device approval pending" >&2; exit 1; }
printf '%s\n' "$state"

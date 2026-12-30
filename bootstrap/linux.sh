#!/bin/bash
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")"
[[ $EUID -eq 0 && -f identity && -f join.sh ]] || { echo "Run a complete bundle as root" >&2; exit 2; }
case "${1:-}" in
    ""|--local|--local-tailscale|--minimal) ;;
    *) exit 2 ;;
esac
# shellcheck source=/dev/null
. /etc/os-release
case "$ID:${VERSION_CODENAME:-}" in
    debian:bookworm|debian:trixie|ubuntu:noble|ubuntu:jammy) ;;
    *) echo "Unsupported image" >&2; exit 2 ;;
esac
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends sudo acl ca-certificates curl python3 python3-apt
if [[ ${1:-} == --minimal ]]; then exit 0; fi
if [[ ${1:-} != --local ]] && ! command -v tailscale >/dev/null; then
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    curl -fsSL "https://pkgs.tailscale.com/stable/$ID/$VERSION_CODENAME.noarmor.gpg" -o "$tmp/repo.gpg"
    echo "3e03dacf222698c60b8e2f990b809ca1b3e104de127767864284e6c228f1fb39  $tmp/repo.gpg" | sha256sum --check
    install -m 0644 "$tmp/repo.gpg" /usr/share/keyrings/fleet-tailscale.gpg
    echo "deb [signed-by=/usr/share/keyrings/fleet-tailscale.gpg] https://pkgs.tailscale.com/stable/$ID $VERSION_CODENAME main" > "$tmp/fleet.list"
    install -m 0644 "$tmp/fleet.list" /etc/apt/sources.list.d/fleet-tailscale.list
    apt-get update
    apt-get install -y --no-install-recommends tailscale
    rm -rf "$tmp"
    trap - EXIT
fi
if ! id worker >/dev/null 2>&1; then
    useradd --create-home --shell /bin/bash worker
fi
if id -nG worker | grep -Eq '(^| )(root|sudo|docker|wheel|admin)( |$)'; then
    echo "Worker must be unprivileged" >&2
    exit 1
fi
if [[ ${1:-} == --local ]]; then exit 0; fi
if [[ $# == 0 ]] && ! id provision >/dev/null 2>&1; then
    # Pre-create provision in the image OR inject its single-use provisioning input.
    pass=/var/run/fleet/provision-password
    [[ -s $pass && ! -L $pass && ! -L /var/run/fleet && -f $pass ]] &&
        [[ $(stat -c '%u:%a' /var/run/fleet) == 0:700 && $(stat -c '%u:%a' "$pass") == 0:600 ]] ||
        { echo "Preconfigure provision or inject its root-only sudo password" >&2; exit 1; }
    # Never enable password-based SSH on a pre-existing public sshd.
    if command -v sshd >/dev/null; then
        echo "Existing sshd: prepare provision with your image's access policy" >&2
        exit 1
    fi
    trap 'rm -f "$pass"' EXIT
    [[ $(awk 'END {print NR}' "$pass") == 1 ]] || exit 1
    useradd --create-home --shell /bin/bash --groups sudo provision
    { printf 'provision:'; cat "$pass"; printf '\n'; } | sed '/^$/d' | chpasswd
    rm -f "$pass"
    trap - EXIT
fi
systemctl enable --now tailscaled
exec /bin/bash ./join.sh "${2:-}"

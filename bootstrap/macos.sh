#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
[[ $EUID -eq 0 && $(uname -sm) == 'Darwin arm64' && -f identity && -f join.sh ]] || exit 2
case "${1:-}" in
    ""|--local|--local-tailscale) ;;
    *) exit 2 ;;
esac
id provision >/dev/null
id worker >/dev/null
if id -Gn worker | grep -Eq '(^| )(admin|wheel|docker)( |$)'; then exit 1; fi
xcode-select -p >/dev/null
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:$PATH"
[[ $(stat -f %Su /opt/homebrew) == provision ]] || { echo "Prepare Homebrew for provision first" >&2; exit 1; }
if [[ ${1:-} != --local ]]; then
    [[ ! -d /Applications/Tailscale.app ]] || { echo "Existing GUI client: do not switch in place" >&2; exit 1; }
    sudo -u provision -H /opt/homebrew/bin/brew install python@3.14 tailscale
    if [[ ! -e /Library/LaunchDaemons/com.tailscale.tailscaled.plist ]]; then
        /opt/homebrew/bin/tailscaled install-system-daemon
    fi
fi
# Standard macOS login shells use path_helper. Keep other path entries intact.
printf '%s\n' /opt/homebrew/bin /opt/homebrew/sbin > /etc/paths.d/fleet-homebrew
chmod 0644 /etc/paths.d/fleet-homebrew
if [[ ${1:-} == --local ]]; then exit 0; fi
exec /bin/bash ./join.sh "${2:-}"

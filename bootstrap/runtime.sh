#!/bin/bash
# Run from the trusted installer tree. Keep Python tooling out of system Python.
set -euo pipefail
umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# A pyenv shim can be on PATH while the active interpreter lacks uv.
if ! uv --version >/dev/null 2>&1; then
    case "$(uname -sm)" in
        'Linux x86_64') target=x86_64-unknown-linux-gnu; digest=5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9 ;;
        'Linux aarch64') target=aarch64-unknown-linux-gnu; digest=8c02faed8eca1fba99194a9ee56c4795ff78d894bb28559cc2898257d7a88fef ;;
        'Darwin arm64') target=aarch64-apple-darwin; digest=9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1 ;;
        *) echo "Unsupported worker platform" >&2; exit 2 ;;
    esac
    if [[ $(uname) == Linux ]] && { [[ ! -s /etc/ssl/certs/ca-certificates.crt ]] ||
            { ! command -v curl >/dev/null && ! command -v python3 >/dev/null; }; }; then
        # A minimal cloud image may lack any HTTPS client. Planning never installs packages.
        unattended=false
        for arg in "$@"; do
            case "$arg" in
                --plan|--help|-h) echo "Install curl and ca-certificates to preview this worker" >&2; exit 1 ;;
                --non-interactive) unattended=true ;;
            esac
        done
        if ! "$unattended"; then
            read -r -p "Install curl and CA certificates for setup [y/N]? " approve
            [[ $approve == [Yy] ]] || exit 1
        fi
        run_bootstrap_apt_get() {
            if [[ $EUID -eq 0 ]]; then
                DEBIAN_FRONTEND=noninteractive apt-get "$@"
            elif "$unattended"; then
                sudo -n env DEBIAN_FRONTEND=noninteractive apt-get "$@"
            else
                sudo env DEBIAN_FRONTEND=noninteractive apt-get "$@"
            fi
        }
        run_bootstrap_apt_get update
        run_bootstrap_apt_get install -y --no-install-recommends curl ca-certificates
    fi
    url="https://github.com/astral-sh/uv/releases/download/0.14.0/uv-$target.tar.gz"
    if command -v curl >/dev/null; then
        curl --fail --silent --show-error --location --retry 2 "$url" -o "$tmp/uv.tar.gz"
    elif command -v python3 >/dev/null; then
        python3 -c 'import sys, urllib.request; urllib.request.urlretrieve(*sys.argv[1:])' "$url" "$tmp/uv.tar.gz"
    else
        echo "Install curl and ca-certificates, then rerun the installer." >&2
        exit 1
    fi
    if [[ $(uname) == Darwin ]]; then
        actual=$(shasum -a 256 "$tmp/uv.tar.gz")
    else
        actual=$(sha256sum "$tmp/uv.tar.gz")
    fi
    [[ ${actual%% *} == "$digest" ]] || { echo "Invalid uv checksum" >&2; exit 1; }
    tar -xzf "$tmp/uv.tar.gz" -C "$tmp" "uv-$target/uv"
    export PATH="$tmp/uv-$target:$PATH"
fi

uv --no-config venv --python 3.14 "$tmp/env"
if [[ ${1:-} == persist ]]; then
    shift
    "$tmp/env/bin/python" scripts/installation.py "$@"
    exit 0
fi
uv --no-config pip sync --python "$tmp/env/bin/python" --require-hashes requirements-controller.lock
export PATH="$tmp/env/bin:$PATH"
"$tmp/env/bin/python" scripts/fleet.py "$@"

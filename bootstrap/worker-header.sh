#!/bin/bash
# Bash must parse the entire compound command before starting installation.
(
    set -euo pipefail
    umask 077
    interactive=true
    for arg in "$@"; do
        case "$arg" in
            --non-interactive|--install-only) interactive=false ;;
            -h|--help)
                echo "Fleet installer"
                echo "  --install-only    install the CLI without applying a profile"
                echo "  [HOST] [--profile PROFILE] [--scope SCOPE] [--with CSV] [--without CSV]"
                echo "  [--plan] [--tailscale] [--non-interactive]"
                exit 0 ;;
        esac
    done
    # With curl | bash, stdin transports the script. Prompts need a separate TTY.
    if ! "$interactive"; then
        exec </dev/null
    elif [[ ! -t 0 ]]; then
        if ! { exec </dev/tty; } 2>/dev/null; then
            echo "Use a terminal (ssh -t) or pass --non-interactive." >&2
            exit 2
        fi
    fi
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    if [[ $(uname) == Darwin ]]; then decode=-D; else decode=-d; fi
    base64 "$decode" <<'__FLEET_ARCHIVE__' | tar -xzf - -C "$work"
__FLEET_PAYLOAD__
__FLEET_ARCHIVE__
    cd "$work"
    if [[ ${1:-} == --install-only ]]; then
        [[ $# == 1 ]] || { echo "Use --install-only by itself" >&2; exit 2; }
        /bin/bash bootstrap/runtime.sh persist
    else
        action=local
        if [[ -f playbooks/group_vars/controllers.yml ]]; then
            action=init
            if [[ $# -gt 0 && $1 != -* ]]; then
                host=$1
                shift
                set -- --name "$host" "$@"
            fi
        fi
        for arg in "$@"; do
            if [[ "$arg" == --plan ]]; then
                /bin/bash fleet "$action" "$@"
                exit 0
            fi
        done
        /bin/bash bootstrap/runtime.sh persist "$action" "$@"
    fi
)

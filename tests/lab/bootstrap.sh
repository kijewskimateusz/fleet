#!/bin/bash
# Run only in a disposable, offline container. Never registers a real device.
set -euo pipefail
test -e /etc/fleet-container-test
cd /bootstrap
install -d -m 700 /var/run/fleet
mkdir /mock
export PATH="/mock:$PATH"
printf '#!/bin/sh\nexit 0\n' >/mock/apt-get
cp /mock/apt-get /mock/systemctl
cat > /mock/tailscale <<'MOCK'
#!/bin/bash
set -eu
case "$1" in
    status)
        if [[ -f /joined ]]; then
            printf '{"BackendState":"Running","Self":{"ID":"example","DNSName":"test-01.example.","Tags":["%s"]}}\n' "$(cat /joined)"
        else
            echo '{"BackendState":"NeedsLogin"}'
            exit 1
        fi ;;
    up)
        [[ ! -e /joined && "$*" == "up --auth-key=file:/var/run/fleet/tailscale.key --hostname=test-01 --ssh --accept-routes=false --accept-dns=false --timeout=60s" ]] || exit 1
        [[ ! -e /refuse ]] || exit 1
        echo tag:lab >/joined ;;
    *) exit 2 ;;
esac
MOCK
chmod +x /mock/*
echo sample > /var/run/fleet/tailscale.key
bash linux.sh --local
test ! -e /joined
test -s /var/run/fleet/tailscale.key
echo sample > /var/run/fleet/tailscale.key
chmod 600 /var/run/fleet/tailscale.key
touch /refuse
if bash linux.sh; then exit 1; fi
test ! -e /var/run/fleet/tailscale.key
rm /refuse
install -m 0600 /dev/null /var/run/fleet/tailscale.key
echo sample > /var/run/fleet/tailscale.key
bash linux.sh --local-tailscale
test ! -e /var/run/fleet/tailscale.key
bash linux.sh
echo tag:other > /joined
if bash linux.sh; then exit 1; fi
echo 'PASS offline bootstrap'

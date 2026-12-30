#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
docker build --quiet -t fleet-lab:debian tests/lab
box=$(docker run --network none --rm -d fleet-lab:debian)
trap 'docker rm -f "$box" >/dev/null' EXIT
docker cp bootstrap "$box:/bootstrap"
docker cp tests/lab/bootstrap.sh "$box:/root/check.sh"
docker exec "$box" bash -ec 'printf "test-01\ntag:lab\n" > /bootstrap/identity; bash /root/check.sh'

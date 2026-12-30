#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PWD/.venv/bin:$PATH"
for s in fleet bootstrap/*.sh scripts/*.sh tests/*.sh tests/lab/*.sh; do bash -n "$s"; done
black --check scripts plugins tests playbooks/library
python -m unittest discover -s tests -v
for play in plan site doctor update; do
    ansible-playbook -i inventories/example/hosts.yml --syntax-check "playbooks/$play.yml"
done
ansible-playbook -i inventories/example/hosts.yml playbooks/plan.yml --limit lab-01
ansible-lint --offline playbooks roles

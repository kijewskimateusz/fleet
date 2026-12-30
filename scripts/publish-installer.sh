#!/bin/bash
# Publish one generated file, independently of the current branch and index.
set -euo pipefail
cd "$(dirname "$0")/.."
repo=kijewskimateusz/fleet
branch=fleet-installer
file_name=fleet-worker.sh
dry_run=false
while [[ $# -gt 0 ]]; do
    case "$1" in
        --full) branch=fleet-cli; file_name=fleet.sh ;;
        --dry-run) dry_run=true ;;
        *) echo "Usage: $0 [--full] [--dry-run]" >&2; exit 2 ;;
    esac
    shift
done
ref="refs/heads/$branch"
if ! "$dry_run"; then
    remote=$(git remote get-url --push --all origin)
    for url in "$remote" "$(git remote get-url origin)"; do
        case "$url" in
            "git@github.com:$repo.git"|"https://github.com/$repo.git"|"https://github.com/$repo") ;;
            *) echo "Unexpected source or destination. Check origin." >&2; exit 1 ;;
        esac
    done
    [[ $(gh api --hostname github.com "repos/$repo" --jq '.visibility') == public ]] ||
        { echo "Publication requires the public $repo repository." >&2; exit 1; }
fi

# A failed build must never publish an old artifact or a local preview.
export FLEET_HOME
FLEET_HOME=$(mktemp -d)
trap 'rm -rf "$FLEET_HOME"' EXIT
if [[ $branch == fleet-cli ]]; then
    ./fleet installer --full
else
    ./fleet installer
fi
file="$FLEET_HOME/bundles/$file_name"
bash -n "$file"
if "$dry_run"; then
    echo "Dry run complete. Nothing published."
    exit 0
fi
blob=$(git hash-object -w --no-filters "$file")
tree=$(printf '100755 blob %s\tinstall.sh\n' "$blob" | git mktree)
parent=$(git ls-remote --heads "$remote" "$ref" | cut -f1)
if [[ -n $parent ]]; then
    git fetch --no-tags --no-write-fetch-head "$remote" "$ref"
    [[ $(git ls-tree --name-only "$parent") == install.sh ]] ||
        { echo "Unexpected contents on $branch. Aborting." >&2; exit 1; }
fi

if [[ -n $parent && $(git rev-parse "$parent^{tree}") == "$tree" ]]; then
    echo "Installer is already up to date."
else
    # First publication is a root commit. Subsequent commits extend only this branch.
    commit=$(git commit-tree "$tree" ${parent:+-p "$parent"} -m "Publish Fleet installer for $branch")
    git push --no-follow-tags origin "$commit:$ref"
fi
echo "curl -fsSL https://raw.githubusercontent.com/$repo/$branch/install.sh | bash"

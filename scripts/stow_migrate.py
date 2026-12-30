"""Detach known Stow links without following application links or losing local data."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

TARGETS = {
    ".hushlogin": "config/.hushlogin",
    ".aerospace.toml": "config/.aerospace.toml",
    ".tmux.conf": "config/.tmux.conf",
    ".gitconfig": "config/.gitconfig",
    ".zsh_plugins.txt": "zsh/.zsh_plugins.txt",
    "zshrc": "zsh/zshrc",
    ".zshrc": "zsh/.zshrc",
    ".streamlit": "streamlit/.streamlit",
    ".ssh/config": "ssh/.ssh/config",
    ".config": "config/.config",
}
STATE = ".fleet-stow-backup"


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def snapshot(path):
    def item(p):
        s = p.lstat()
        if stat.S_ISLNK(s.st_mode):
            data = os.readlink(p)
        elif stat.S_ISREG(s.st_mode):
            with p.open("rb") as stream:
                data = hashlib.file_digest(stream, "sha256").hexdigest()
        else:
            check(stat.S_ISDIR(s.st_mode), f"Unsupported file: {p}")
            data = None
        return [s.st_mode, s.st_uid, s.st_gid, data]

    files = [path]
    if path.is_dir() and not path.is_symlink():
        files.extend(path.rglob("*"))
    return {str(p.relative_to(path)): item(p) for p in files}


def copy(source, dest):
    if sys.platform == "darwin":
        # Preserve macOS metadata and ACLs as well as symlinks inside directories.
        subprocess.run(["/usr/bin/ditto", source, dest], check=True)
    elif source.is_dir():
        shutil.copytree(source, dest, symlinks=True)
    else:
        shutil.copy2(source, dest, follow_symlinks=False)


def inspect(home, repo):
    check(
        not (home / ".databrickscfg").is_symlink(),
        "Move private Databricks credentials first",
    )
    check(not (home / ".ssh").is_symlink(), "Unexpected .ssh symlink")
    records = {}
    for rel, target in TARGETS.items():
        p = home / rel
        if not p.is_symlink():
            continue
        src = repo / target
        check(
            p.resolve(strict=True) == src and src.resolve() == src,
            f"Unexpected link {p}",
        )
        records[rel] = {"link": os.readlink(p), "contents": snapshot(src)}
    return records


def restore(home, repo):
    state = home / STATE
    check(
        not state.is_symlink() and state.stat().st_mode & 0o077 == 0, "Insecure journal"
    )
    records = json.loads((state / "journal.json").read_text())
    check(not (home / ".ssh").is_symlink(), "Unexpected .ssh symlink")
    for rel, record in records.items():
        src = repo / TARGETS[rel]
        saved = state / "links" / rel
        if not saved.is_symlink():
            continue
        check(os.readlink(saved) == record["link"], "Backup link changed")
        check(
            ((home / rel).parent / record["link"]).resolve() == src,
            "Backup link mismatch",
        )
        check(snapshot(src) == record["contents"], f"Stow source changed: {rel}")
        check(not (home / rel).is_symlink(), f"Unexpected new symlink: {rel}")
    for rel in reversed(records):
        saved = state / "links" / rel
        if saved.is_symlink():
            p = home / rel
            retained = state / "detached" / rel
            retained.parent.mkdir(parents=True, exist_ok=True)
            if p.exists():
                check(not retained.exists(), f"Retained copy exists: {rel}")
                p.rename(retained)
            saved.rename(p)
    print(f"Links restored. Retained detached data in {state}")


def detach(home, repo):
    records = inspect(home, repo)
    check(records, "No matching links")
    state = home / STATE
    state.mkdir(mode=0o700)
    for rel, record in records.items():
        staged = state / "prepared" / rel
        staged.parent.mkdir(parents=True, exist_ok=True)
        copy(repo / TARGETS[rel], staged)
        check(snapshot(staged) == record["contents"], f"Failed copy: {rel}")
    (state / "journal.json").write_text(json.dumps(records))
    check(inspect(home, repo) == records, "Files changed while preparing migration")
    try:
        for rel, record in records.items():
            p = home / rel
            saved = state / "links" / rel
            saved.parent.mkdir(parents=True, exist_ok=True)
            check(
                os.readlink(p) == record["link"]
                and snapshot(repo / TARGETS[rel]) == record["contents"],
                rel,
            )
            p.rename(saved)
            (state / "prepared" / rel).rename(p)
    except BaseException:
        restore(home, repo)
        raise
    print(
        f"Detached {len(records)} links. Keep {state} and original sources for rollback."
    )


def rehearse(home, repo):
    records = inspect(home, repo)
    with tempfile.TemporaryDirectory() as tmp:
        shadow = Path(tmp).resolve()
        for rel, record in records.items():
            src = shadow / "dotfiles" / TARGETS[rel]
            src.parent.mkdir(parents=True, exist_ok=True)
            copy(repo / TARGETS[rel], src)
            p = shadow / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.symlink_to(os.path.relpath(src, p.parent))
        saved = inspect(shadow, shadow / "dotfiles")
        detach(shadow, shadow / "dotfiles")
        for rel, record in records.items():
            check(snapshot(shadow / rel) == record["contents"], rel)
        restore(shadow, shadow / "dotfiles")
        check(inspect(shadow, shadow / "dotfiles") == saved, "Restore failed")
    print("Rehearsal OK. No changes to live links.")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "rehearse", "detach", "restore"))
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path.home() / "dotfiles",
        help="Path to the original Stow checkout (default: ~/dotfiles)",
    )
    args = parser.parse_args()
    home = Path.home().resolve()
    repo = args.repo.expanduser().resolve(strict=True)
    if args.action == "plan":
        print(*inspect(home, repo), sep="\n")
    else:
        {"rehearse": rehearse, "detach": detach, "restore": restore}[args.action](
            home, repo
        )

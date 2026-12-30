"""Disposable Git remote for CLI and SSH integration tests. No real remotes."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def environment(work):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_ALLOW_PROTOCOL="file",
        FLEET_HOME=str(work / "state"),
    )
    return env


def git(work, *args):
    return subprocess.check_output(
        ["git", "-C", str(work / "src"), *args],
        text=True,
        env=environment(work),
        stderr=subprocess.PIPE,
    ).strip()


def setup_remote(work):
    source = work / "src"
    source.mkdir()
    for filename in [
        "fleet",
        "ansible.cfg",
        "requirements-controller.lock",
        "catalog.yml",
    ]:
        shutil.copy(ROOT / filename, source / filename)
    for folder in ["scripts", "roles", "bootstrap", "plugins", "playbooks"]:
        shutil.copytree(
            ROOT / folder, source / folder, ignore=shutil.ignore_patterns("__pycache__")
        )
    git(work, "init", "-b", "master")
    git(work, "config", "user.name", "Test")
    git(work, "config", "user.email", "test@example.invalid")
    git(work, "init", "--bare", "-b", "master", str(work / "origin.git"))
    git(work, "remote", "add", "origin", str(work / "origin.git"))
    git(work, "add", ".")
    git(work, "commit", "-m", "Published baseline")
    git(work, "push", "origin", "master")
    (source / ".venv").symlink_to(ROOT / ".venv")
    return source


if __name__ == "__main__":
    setup_remote(Path(sys.argv[1]).resolve())

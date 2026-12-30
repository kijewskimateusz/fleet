"""Resolve the release branch once, independently of the user's Git checkout."""

import os
import subprocess
import tarfile
import tempfile
from contextlib import contextmanager
from pathlib import Path

BRANCH = "refs/heads/master"
PUBLIC_ORIGIN = "https://github.com/kijewskimateusz/fleet.git"
PUBLIC_URLS = {
    PUBLIC_ORIGIN,
    PUBLIC_ORIGIN.removesuffix(".git"),
    "git@github.com:kijewskimateusz/fleet.git",
}
REQUIRED = (
    "scripts/fleet.py",
    "ansible.cfg",
    "playbooks/site.yml",
    "playbooks/plan.yml",
)
DIRECTORIES = ("playbooks/", "roles/", "plugins/", "bootstrap/")
FILES = {
    *REQUIRED,
    "fleet",
    "scripts/installation.py",
    "scripts/arguments.py",
    "scripts/catalog.py",
    "scripts/published.py",
    "catalog.yml",
    "requirements-controller.lock",
}


@contextmanager
def snapshot(root, origin=None):
    """Fetch into a fresh object store. A failed fetch has no cached fallback."""
    env = os.environ.copy()
    for key in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    ):
        env.pop(key, None)

    def git(*args):
        return subprocess.check_output(
            ["git", *args], cwd=root, env=env, stderr=subprocess.PIPE, text=True
        ).strip()

    with tempfile.TemporaryDirectory(prefix="fleet-release-") as tmp:
        db = Path(tmp) / "objects.git"
        tree = Path(tmp) / "source"
        tree.mkdir()
        try:
            url = origin or git("remote", "get-url", "origin")
            git("init", "--quiet", "--bare", str(db))
            git(
                "--git-dir",
                str(db),
                "fetch",
                "--quiet",
                "--depth=1",
                "--no-tags",
                "--no-recurse-submodules",
                "--",
                url,
                BRANCH,
            )
            sha = git(
                "--git-dir", str(db), "rev-parse", "--verify", "FETCH_HEAD^{commit}"
            )
            tracked = git(
                "--git-dir", str(db), "ls-tree", "-r", "--name-only", "-z", sha
            )
            sources = [
                p
                for p in tracked.split("\0")
                if p in FILES or p.startswith(DIRECTORIES)
            ]
            for path in REQUIRED:
                if path not in sources:
                    raise ValueError(
                        f"Fleet is missing {path} on origin/master ({sha}). No local fallback."
                    )
            archive = Path(tmp) / "source.tar"
            git(
                "--git-dir",
                str(db),
                "--literal-pathspecs",
                "archive",
                "--format=tar",
                "-o",
                str(archive),
                sha,
                "--",
                *sources,
            )
        except subprocess.CalledProcessError:
            # URLs and Git error messages can include credentials.
            raise ValueError(
                "Cannot fetch origin/master. Check the remote, branch and access. No local fallback."
            ) from None

        with tarfile.open(archive, "r:") as tar:
            for entry in tar:
                if entry.isdir() or not (
                    entry.name in FILES or entry.name.startswith(DIRECTORIES)
                ):
                    continue
                if not entry.isfile() or ".." in Path(entry.name).parts:
                    raise ValueError(
                        f"Unexpected link or path in origin/master: {entry.name}"
                    )
                tar.extract(entry, tree, filter="data")
        for path in REQUIRED:
            if not (tree / path).is_file():
                raise ValueError(
                    f"Fleet is missing {path} on origin/master ({sha}). No local fallback."
                )
        # Only the official repository can set a portable default. Never embed
        # another remote, a local checkout path or credentials in an installer.
        if url in PUBLIC_URLS:
            (tree / "FLEET_SOURCE").write_text(PUBLIC_ORIGIN + "\n")
        print(f"Source: origin/master @ {sha}", flush=True)
        yield tree, sha

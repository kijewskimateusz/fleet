"""Install a verified bundle into a per-user release directory."""

import fcntl
import hashlib
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

MARKER = "# Managed by Fleet"


def install(source, home, bindir):
    source = source.resolve()
    if (source / ".git").exists() or (source / ".venv").exists():
        raise ValueError("Install only an extracted bundle. Use ./fleet self-install.")
    home = home.parent.resolve() / home.name
    if home.is_symlink() or home.is_relative_to(source):
        raise ValueError("Invalid Fleet home")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if home.stat().st_uid != os.getuid() or home.stat().st_mode & 0o077:
        raise ValueError(f"Fleet needs a private directory: {home}")
    bindir.mkdir(mode=0o755, parents=True, exist_ok=True)
    bindir = bindir.resolve()
    binary = bindir / "fleet"
    if binary.is_symlink() or (
        binary.exists()
        and (
            not binary.is_file()
            or not binary.read_bytes().startswith(f"#!/bin/bash\n{MARKER}\n".encode())
        )
    ):
        raise ValueError(f"Refusing to overwrite {binary}. Choose FLEET_BIN_DIR.")
    releases = home / "releases"
    if releases.is_symlink():
        raise ValueError("Unexpected releases link")
    releases.mkdir(mode=0o700, exist_ok=True)
    # This directory is the extracted allowlisted tarball, never a Git checkout.
    digest = hashlib.sha256()
    for path in sorted(source.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Unexpected link: {path.name}")
        if path.is_file():
            digest.update(path.relative_to(source).as_posix().encode() + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    release = releases / digest.hexdigest()
    if release.is_symlink():
        raise ValueError("Unexpected release link")
    if not release.exists():
        try:
            shutil.copytree(source, release)
            (release / "fleet").chmod(0o700)
            # Venv scripts contain absolute paths, so build in the final directory.
            subprocess.run(
                ["uv", "--no-config", "venv", "--python", sys.executable, ".venv"],
                cwd=release,
                check=True,
            )
            subprocess.run(
                [
                    "uv",
                    "--no-config",
                    "pip",
                    "sync",
                    "--python",
                    ".venv/bin/python",
                    "--require-hashes",
                    "requirements-controller.lock",
                ],
                cwd=release,
                check=True,
            )
            (release / ".installed").touch()
            # The invoking controller can hold its own state lock throughout setup.
            with tempfile.TemporaryDirectory() as test_home:
                subprocess.run(
                    [release / "fleet", "tools"],
                    stdout=subprocess.DEVNULL,
                    env=dict(os.environ, FLEET_HOME=test_home),
                    check=True,
                )
        except BaseException:
            shutil.rmtree(release, ignore_errors=True)
            raise
    if (
        not (release / ".installed").is_file()
        or not (release / ".venv/bin/ansible-playbook").is_file()
    ):
        raise ValueError(f"Incomplete release: {release}")
    # Switch only after setup succeeds. Never rewrite shell startup files.
    with tempfile.NamedTemporaryFile(mode="w", dir=bindir, delete=False) as out:
        out.write(f"#!/bin/bash\n{MARKER}\n")
        out.write(f"export FLEET_HOME={shlex.quote(str(home))}\n")
        out.write(f"export FLEET_BIN_DIR={shlex.quote(str(bindir))}\n")
        out.write(f'exec {shlex.quote(str(release / "fleet"))} "$@"\n')
        os.fchmod(out.fileno(), 0o700)
    os.replace(out.name, binary)
    print(f"Installed {binary}", flush=True)
    if str(bindir) not in os.environ["PATH"].split(os.pathsep):
        print(
            f'Add to PATH: export PATH={shlex.quote(str(bindir))}:"$PATH"', flush=True
        )
    return binary


if __name__ == "__main__":
    os.umask(0o077)
    home = Path(
        os.environ.get("FLEET_HOME", Path.home() / ".local/share/fleet")
    ).expanduser()
    default_bin = (
        home / "bin" if "FLEET_HOME" in os.environ else Path.home() / ".local/bin"
    )
    bindir = Path(os.environ.get("FLEET_BIN_DIR", default_bin)).expanduser()
    try:
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        if (
            home.is_symlink()
            or home.stat().st_uid != os.getuid()
            or home.stat().st_mode & 0o077
        ):
            raise ValueError(f"Fleet needs a private directory: {home}")
        with (home / ".install.lock").open("a") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            binary = install(Path(__file__).resolve().parents[1], home, bindir)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"Fleet installation failed: {error}")
    if len(sys.argv) > 1:
        os.execv(binary, [str(binary), *sys.argv[1:]])
    print("Next: fleet init")

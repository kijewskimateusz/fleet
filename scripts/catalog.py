"""Edit a Fleet checkout without running any code from it."""

import os
from pathlib import Path
import subprocess
import tempfile

import yaml


def require(test, message):
    if not test:
        raise ValueError(message)


def checkout(path):
    """Only allow the root of a Fleet working tree, including Git worktrees."""
    root = Path(path)
    require(
        root.is_absolute()
        and root.resolve() == root
        and (root / ".git").exists()
        and not (root / ".installed").exists()
        and (root / "scripts/fleet.py").is_file()
        and (root / "roles").is_dir()
        and (root / "catalog.yml").is_file()
        and not (root / "catalog.yml").is_symlink(),
        f"Expected a Fleet Git checkout with catalog.yml: {root}",
    )
    result = subprocess.run(
        ["git", "-C", root, "rev-parse", "--show-toplevel"],
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        capture_output=True,
        text=True,
    )
    require(
        result.returncode == 0 and Path(result.stdout.rstrip("\n")).resolve() == root,
        f"Invalid Git checkout: {root}",
    )
    return root


def check_references(name, root, home):
    paths = [
        home / "local/machine.yml",
        home / "local/worker.yml",
        *(root / "playbooks/group_vars").glob("*.yml"),
        *(home / "inventories").glob("*/*_vars/*.yml"),
    ]
    for path in paths:
        if not path.is_file() or path.resolve() != path:
            continue
        data = yaml.safe_load(path.read_text()) or {}
        if isinstance(data, dict):
            for key in (
                "profile_roles",
                "extra_roles",
                "disabled_roles",
                "config_only_roles",
                "allowed_roles",
                "scope_roles",
            ):
                if name in (data.get(key) or []):
                    raise ValueError(
                        f"{name} is used by {path} ({key}). Remove the reference first."
                    )


def manage(args, root, home, registry):
    operation = args.operation or "list"
    section = args.action
    if root is None:
        require(
            operation in ("list", "show"),
            "The installed catalog is read-only. Use fleet repo PATH to link a Fleet checkout.",
        )
        native = registry["NATIVE"]
        book = registry["SHARED"]
    else:
        path = root / "catalog.yml"
        native = registry["catalog"](root)
        book = registry["validate_catalog"](registry["load_catalog"](path), native)
    if operation in ("list", "show"):
        if section == "apps":
            for name, spec in sorted({**native, **book["apps"]}.items()):
                for kind in ("brew", "cask"):
                    if kind in spec:
                        print(f"{name:24} {kind:6} {spec[kind]}")
        else:
            bundles = book["bundles"]
            if operation == "show":
                require(args.name in bundles, f"Unknown bundle: {args.name}")
                print(args.name, *bundles[args.name])
            else:
                for name, members in sorted(bundles.items()):
                    print(f"{name:24}", *members)
                if not bundles:
                    print(
                        "No bundles."
                        + (" Use fleet bundles create NAME TOOL ..." if root else "")
                    )
        print(f"Editable catalog: {path}" if root else "Installed catalog (read-only)")
        return

    entries = book[section]
    name = args.name
    if operation == "create" or (section == "apps" and operation == "add"):
        require(name not in entries, f"{name} already exists")
    else:
        require(name in entries, f"{name} is not defined in {path}")

    if operation == "delete" or (section == "apps" and operation == "remove"):
        check_references(name, root, home)
        if section == "apps":
            for bundle, tools in book["bundles"].items():
                require(name not in tools, f"{name} is used by bundle {bundle}")
        del entries[name]
    elif section == "apps":
        kind = "brew" if args.brew is not None else "cask"
        token = getattr(args, kind) or name
        for key, spec in {**native, **entries}.items():
            require(spec.get(kind) != token, f"{token} is already registered as {key}")
        entries[name] = {kind: token}
    elif operation == "create":
        entries[name] = args.members
    elif operation == "add":
        entries[name] = [*entries[name], *args.members]
    else:
        missing = set(args.members) - set(entries[name])
        require(not missing, f"Not in bundle {name}: {', '.join(sorted(missing))}")
        entries[name] = [item for item in entries[name] if item not in args.members]
        require(
            entries[name],
            f"Use fleet bundles delete {name} to remove the entire bundle",
        )

    # Validate the resulting namespace and all references before replacing the file.
    registry["validate_catalog"](book, native)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        yaml.safe_dump(book, out, sort_keys=False, explicit_start=True)
    os.replace(out.name, path)
    print(f"Saved {path} (working tree only)")

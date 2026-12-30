#!/usr/bin/python
"""Reconcile only known configuration files. Never send local contents back."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from ansible.module_utils.basic import AnsibleModule

STATE = ".fleet-preferences.json"
MANAGED = {
    ".zshrc",
    ".zsh_plugins.txt",
    "zshrc/aliases.zsh",
    "zshrc/antidote.zsh",
    "zshrc/databricks.zsh",
    "zshrc/devbox.zsh",
    "zshrc/direnv.zsh",
    "zshrc/ghostty.zsh",
    "zshrc/homebrew.zsh",
    "zshrc/keybindings.zsh",
    "zshrc/ngrok.zsh",
    "zshrc/node.zsh",
    "zshrc/opencode.zsh",
    "zshrc/openjdk.zsh",
    "zshrc/plugins.zsh",
    "zshrc/poetry.zsh",
    "zshrc/pyenv.zsh",
    "zshrc/starship.zsh",
    "zshrc/zoxide.zsh",
    ".config/git/ignore",
    ".config/gh/config.yml",
    ".streamlit/config.toml",
    ".tmux.conf",
    ".aerospace.toml",
    ".config/starship.toml",
    ".config/ghostty/config",
    ".config/kitty/kitty.conf",
    ".config/kitty/current-theme.conf",
}


def current(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_nlink != 1
    ):
        raise ValueError(f"Refusing unexpected file or link: {path}")
    return path.read_bytes()


def digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def replace(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.replace(name, path)
        finally:
            name.unlink(missing_ok=True)


def reconcile(home, revision, files, operation, check, partial=False):
    if revision is None:
        if operation not in ("status", "adopt"):
            raise ValueError("A published revision is required")
    elif not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", revision):
        raise ValueError("Invalid source revision")
    if not files.keys() <= MANAGED or not home.is_absolute() or home.resolve() != home:
        raise ValueError("Unexpected home or unmanaged preference path")
    state_path = home / STATE
    raw = current(state_path)
    state = json.loads(raw) if raw is not None else {"revision": None, "files": {}}
    if not isinstance(state, dict) or not isinstance(state.get("files"), dict):
        raise ValueError("Invalid preference state")
    baseline = state["files"]
    states, desired, changes, conflicts = {}, {}, [], []
    for rel, text in files.items():
        path = home / rel
        if path.parent.resolve() != path.parent:
            raise ValueError(f"Refusing linked parent: {rel}")
        desired[rel] = digest(text.encode())
        actual = digest(current(path))
        if actual == desired[rel]:
            states[rel] = "current"
        elif actual is not None and actual == baseline.get(rel):
            states[rel] = "update available"
            changes.append(rel)
        else:
            # Missing or unrecognized files have no safe overwrite baseline.
            if rel not in baseline:
                states[rel] = "unmanaged" if actual else "missing"
            elif desired[rel] == baseline[rel]:
                states[rel] = "local changes"
            else:
                states[rel] = "conflict"
            conflicts.append(rel)

    # Older receipts store one revision. A targeted sync must preserve both the
    # checksums and the last successful revisions of all unrelated modules.
    revisions = state.get("revisions", {})
    if not isinstance(revisions, dict):
        raise ValueError("Invalid preference revisions")
    versions = {revisions.get(rel, state.get("revision")) for rel in files}
    applied = "mixed" if len(versions) > 1 else next(iter(versions), None)
    result = dict(
        changed=False,
        states=states,
        applied=applied or ("local" if baseline else "unknown"),
    )
    if operation == "adopt":
        if partial or not files or changes or conflicts:
            return dict(
                result,
                failed=True,
                msg="Adoption requires a complete, matching profile. Check fleet status. "
                + ", ".join(changes + conflicts),
            )
        if raw is not None:
            if baseline != desired:
                raise ValueError("Refusing to replace an existing preference baseline")
            return result
        # This records only matching bytes. It never writes a preference or
        # claims a published revision for an unpushed working tree.
        if not check:
            receipt = {"revision": revision, "files": desired}
            replace(state_path, (json.dumps(receipt, sort_keys=True) + "\n").encode())
        return dict(result, changed=True, applied=revision or "local")
    if partial and not files:
        return result
    if operation == "status":
        return result
    if operation == "sync" and conflicts:
        return dict(
            result, failed=True, msg="Local files protected: " + ", ".join(conflicts)
        )

    # Installation seeds missing files. Only sync may update an existing preference.
    if operation == "seed" and (changes or conflicts):
        return result
    new_state = {"revision": revision, "files": desired}
    if partial:
        new_state = dict(state, files={**baseline, **desired})
        if revision != state.get("revision") or revisions:
            new_state["revisions"] = {**revisions, **dict.fromkeys(files, revision)}
    result["changed"] = bool(changes) or new_state != state
    if check or not result["changed"]:
        return result
    for rel in changes:
        path = home / rel
        if (
            path.parent.resolve() != path.parent
            or digest(current(path)) != baseline[rel]
        ):
            raise ValueError(f"File changed during sync: {rel}")
        replace(path, files[rel].encode())
        states[rel] = "updated"
    replace(state_path, (json.dumps(new_state, sort_keys=True) + "\n").encode())
    return dict(result, applied=revision)


def main():
    module = AnsibleModule(
        argument_spec=dict(
            home=dict(type="path", required=True),
            revision=dict(type="str"),
            files=dict(type="dict", required=True, no_log=True),
            partial=dict(type="bool", default=False),
            operation=dict(choices=["seed", "sync", "status", "adopt"], required=True),
        ),
        supports_check_mode=True,
    )
    args = module.params
    try:
        result = reconcile(
            Path(args["home"]),
            args["revision"],
            args["files"],
            args["operation"],
            module.check_mode,
            args["partial"],
        )
    except (OSError, ValueError) as error:
        module.fail_json(msg=str(error))
    if result.get("failed"):
        module.fail_json(**result)
    module.exit_json(**result)


if __name__ == "__main__":
    main()

"""Manage this machine's profile or explicitly target an SSH inventory."""

import base64
from contextlib import contextmanager
import fcntl
import gzip
import hashlib
import io
import json
import os
import platform
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit

import yaml
from ansible.errors import AnsibleFilterError

if __package__:
    from . import catalog
else:
    import catalog

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(
    os.environ.get("FLEET_HOME", Path.home() / ".local/share/fleet")
).expanduser()
HOME = HOME.parent.resolve() / HOME.name
PROFILES = ("controller", "workstation", "worker")
LOCAL_PROFILES = (*PROFILES, "minimal")
ACTIONS = ("plan", "apply", "doctor", "update", "sync", "status")
INSTALLED = (ROOT / ".installed").is_file()
WORKER_ONLY = not (ROOT / "playbooks/group_vars/controllers.yml").is_file()
LOCAL_STATE = "machine.yml"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def private(path):
    resolved = path.resolve()
    require(not resolved.is_relative_to(ROOT), f"Private data under checkout: {path}")
    require(path.absolute() == resolved, f"Unexpected link in private path: {path}")
    return path


def name(value, scope=False):
    pattern = r"[a-z][a-z0-9_]{0,40}" if scope else r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?"
    require(
        isinstance(value, str)
        and re.fullmatch(pattern, value)
        and value
        not in {"all", "ungrouped", "localhost", *(p + "s" for p in LOCAL_PROFILES)},
        f"Invalid name: {value}",
    )
    return value


def read(path, default=None):
    private(path)
    if not path.exists():
        return default
    data = yaml.safe_load(path.read_text())
    require(isinstance(data, dict), f"Expected a YAML mapping: {path}")
    return data


def write(path, data):
    private(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        yaml.safe_dump(data, f, sort_keys=False, explicit_start=True)
    os.replace(f.name, path)


@contextmanager
def lock():
    private(HOME).mkdir(parents=True, exist_ok=True, mode=0o700)
    require(
        HOME.stat().st_uid == os.getuid() and HOME.stat().st_mode & 0o077 == 0,
        f"Use a private directory (chmod 700): {HOME}",
    )
    with private(HOME / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def play(
    action,
    directory,
    scope,
    limit,
    check=False,
    ask=False,
    secret=None,
    *,
    local=False,
    revision=None,
    tool=None,
    working_catalog=None,
):
    playbook = "site" if action in ("apply", "sync", "status", "adopt") else action
    variables = {"fleet_requested_scope": scope, "fleet_local_machine": local}
    if tool:
        variables["fleet_tool"] = tool
    if local:
        variables["fleet_local_system"] = platform.system()
    if revision:
        variables["fleet_revision"] = revision
    elif working_catalog is not None:
        variables["fleet_working_catalog"] = working_catalog
    if action == "adopt":
        require(local and not tool, "Adoption requires the whole local profile")
        variables["fleet_adopt"] = True
    if action in ("sync", "status", "adopt"):
        variables["fleet_preferences_only"] = True
        variables["fleet_read_only"] = action == "status"
    cmd = [
        "ansible-playbook",
        "-i",
        str(directory / "hosts.yml"),
        f"playbooks/{playbook}.yml",
        "--limit",
        limit,
        "-e",
        json.dumps(variables),
    ]
    if check or action == "status":
        cmd.append("--check")
    if ask:
        cmd.append("--ask-become-pass")
    if secret:
        path = Path(secret).expanduser().absolute()
        require(
            path.is_file()
            and path.stat().st_uid == os.getuid()
            and path.stat().st_mode & 0o077 == 0
            and not path.resolve().is_relative_to(ROOT),
            "Use a private become password file outside the checkout",
        )
        cmd.extend(["--become-password-file", str(path)])
    env = os.environ.copy()
    env["ANSIBLE_CONFIG"] = str(ROOT / "ansible.cfg")
    if revision:
        # A local ANSIBLE_ROLES_PATH or plugin override must not shadow the release.
        for key in list(env):
            if key.startswith("ANSIBLE_") and (
                key.endswith("_PLUGINS")
                or key
                in {"ANSIBLE_ROLES_PATH", "ANSIBLE_LIBRARY", "ANSIBLE_MODULE_UTILS"}
            ):
                del env[key]
    subprocess.run(cmd, check=True, cwd=ROOT, env=env)


def members(groups):
    return {h: p for p in PROFILES for h in groups.get(p + "s", {}).get("hosts", {})}


def role_list(value):
    return [x.strip() for x in value.split(",") if x.strip()]


def initialize(args, directory, inventory):
    host = args.host
    groups = inventory["all"]["children"]
    require(host not in groups, "Host name conflicts with an inventory group")
    previous = members(groups).get(host)
    require(
        bool(previous) == args.edit, "Host exists (use --edit) or edit target missing"
    )
    profile = args.profile or previous
    if not args.non_interactive:
        profile = (
            input(
                f"Profile [worker/workstation/controller] ({profile or 'worker'}): "
            ).strip()
            or profile
            or "worker"
        )
    require(
        profile in PROFILES and (not previous or profile == previous),
        "Select a valid profile. Recreate to change identity.",
    )
    targets = groups.setdefault(profile + "s", {"hosts": {}})["hosts"]
    require(not args.user or profile == "workstation", "--user requires a workstation")
    if profile == "workstation":
        login = args.user or targets.get(host, {}).get("ansible_user")
        if not login and not args.non_interactive:
            login = input("Remote macOS user (Homebrew owner): ").strip()
        require(
            login and login != "root" and re.fullmatch(r"[a-z_][a-z0-9_-]*", login),
            "Provide the non-root macOS account using --user",
        )
        require(
            not previous or targets[host]["ansible_user"] == login,
            "Cannot change account on edit",
        )
    else:
        login = "provision"
    targets.setdefault(
        host,
        (
            {"ansible_connection": "local"}
            if profile == "controller"
            else {"ansible_host": host, "ansible_user": login}
        ),
    )
    if args.group:
        group = name(args.group, scope=True)
        require(
            not group.startswith("scope_") and group not in members(groups),
            "Reserved group name",
        )
        groups.setdefault(group, {"hosts": {}})["hosts"][host] = {}
    groups.setdefault("scope_" + args.scope, {"hosts": {}})["hosts"][host] = {}
    scopepath = Path("group_vars") / f"scope_{args.scope}.yml"
    hostpath = Path("host_vars") / f"{host}.yml"
    var = read(directory / hostpath, {})
    scopevars = read(
        directory / scopepath,
        {"fleet_tag": "tag:" + args.scope.replace("_", "-"), "scope_roles": []},
    )
    book = working_catalog()
    customize(args, profile, scopevars, var, book)
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        stage = Path(tmp)
        for key, data in [
            (scopepath, scopevars),
            (hostpath, var),
            ("hosts.yml", inventory),
        ]:
            write(stage / key, data)
        play("plan", stage, args.scope, host, working_catalog=book)
    if not args.non_interactive and input("Save inventory [y/N]? ").lower() != "y":
        return
    if not (directory / scopepath).exists():
        write(directory / scopepath, scopevars)
    write(directory / hostpath, var)
    if not previous or args.group:
        write(directory / "hosts.yml", inventory)
    print("Saved", directory)


def registry():
    # Resolve relative to the selected snapshot, including during installer builds.
    return runpy.run_path(str(ROOT / "plugins/filter/selection.py"))


def repository():
    if not INSTALLED:
        return ROOT
    if WORKER_ONLY:
        return None
    path = read(HOME / "local/repo.yml", {}).get("path")
    if path is None:
        return None
    require(isinstance(path, str) and path, "Invalid Fleet repository path")
    if not Path(path).exists():
        print(
            f"Checkout unavailable: {path}. Use fleet repo PATH or fleet repo --detach.",
            file=sys.stderr,
        )
        return None
    return catalog.checkout(path)


def link_repository(root):
    root = catalog.checkout(root)
    require(
        not HOME.is_relative_to(root), "Keep Fleet's private state outside the checkout"
    )
    write(HOME / "local/repo.yml", {"path": str(root)})
    print(f"Editable catalog: {root / 'catalog.yml'}")


def repo_command(args):
    if not args.path and not args.detach:
        root = repository()
        require(root, "No editable checkout. Use fleet repo PATH with the full CLI.")
        print(root)
        return
    require(
        INSTALLED and not WORKER_ONLY, "Use the installed full CLI to link a checkout"
    )
    if args.detach:
        private(HOME / "local/repo.yml").unlink(missing_ok=True)
        print("Using the installed catalog (read-only)")
        return
    caller = Path(os.environ.get("FLEET_CALLER_DIR", os.getcwd()))
    link_repository((caller / Path(args.path).expanduser()).resolve())


def working_catalog():
    """Only unpinned operations can use the linked checkout's YAML data."""
    root = repository() if INSTALLED else None
    if root is None:
        return None
    source = registry()
    return source["validate_catalog"](source["load_catalog"](root / "catalog.yml"))


def available(profile, book=None):
    source = registry()
    if book is None:
        book = source["SHARED"]
    tools = {
        key: spec
        for key, spec in {**source["NATIVE"], **book["apps"]}.items()
        if (profile != "worker" or spec.get("worker"))
        and (profile != "controller" or not spec.get("agent"))
    }
    bundles = {
        k: v for k, v in book["bundles"].items() if all(name in tools for name in v)
    }
    return tools, bundles


def customize(args, profile, scopevars, var, book=None):
    if not args.non_interactive:
        defaults = yaml.safe_load(
            (ROOT / "playbooks/group_vars" / f"{profile}s.yml").read_text()
        )
        print(
            "Profile:",
            *defaults["profile_roles"],
            "| Scope:",
            *scopevars.get("scope_roles", []),
        )
        tools, bundles = available(profile, book)
        print("Available:", *tools)
        if bundles:
            print("Bundles:", *bundles)
    for field, opt, prompt in [
        ("extra_roles", args.enable, "Add"),
        ("disabled_roles", args.disable, "Disable"),
    ]:
        if opt is None and not args.non_interactive:
            entry = input(
                f"{prompt} (CSV, '-' clears) [{','.join(var.get(field,[]))}]: "
            ).strip()
            opt = ("" if entry == "-" else entry) if entry else None
        if opt is not None:
            var[field] = role_list(opt)
    require(
        not set(var.get("extra_roles", [])).intersection(var.get("disabled_roles", [])),
        "Conflicting options",
    )


def bootstrap_local(stage, host, tag, enroll, interactive, *, minimal=False):
    system = platform.system()
    require(system in ("Linux", "Darwin"), "Expected Linux or macOS")
    require(os.getuid() != 0 or system == "Linux", "Run on macOS as provision")
    if system == "Darwin":
        require(
            subprocess.check_output(["id", "-un"], text=True).strip() == "provision",
            "Run on the Mac mini as the Homebrew owner provision",
        )
    script = "linux.sh" if system == "Linux" else "macos.sh"
    for filename in (script, "join.sh"):
        shutil.copyfile(ROOT / "bootstrap" / filename, stage / filename)
    (stage / "identity").write_text(host + "\n" + tag + "\n")
    command = ["/bin/bash", str(stage / script)]
    if os.getuid() != 0:
        command = ["sudo", *([] if interactive else ["-n"]), *command]
    command.append(
        "--minimal" if minimal else "--local-tailscale" if enroll else "--local"
    )
    if interactive and enroll:
        command.append("--prompt")
    subprocess.run(command, check=True)


def local_node_id(host, tag):
    binary = (
        "/opt/homebrew/bin/tailscale" if platform.system() == "Darwin" else "tailscale"
    )
    status = json.loads(subprocess.check_output([binary, "status", "--json"]))
    node = status.get("Self") or {}
    require(
        status.get("BackendState") == "Running"
        and node.get("DNSName", "").split(".")[0] == host
        and tag in (node.get("Tags") or [])
        and node.get("ID"),
        "Check the local Tailscale service, MagicDNS name and expected tag.",
    )
    return node["ID"]


def installed_revision():
    stamp = ROOT / "FLEET_REVISION"
    if not INSTALLED or not stamp.is_file():
        return None
    revision = stamp.read_text().strip()
    require(
        re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", revision),
        "Invalid installed revision",
    )
    return revision


def machine_state():
    current = read(HOME / "local" / LOCAL_STATE)
    if current is None:
        # Worker installations before the persistent CLI used this location.
        current = read(HOME / "local/worker.yml", {})
        if current:
            current["profile"] = "worker"
    return current


def default_hostname():
    host = re.sub(r"[^a-z0-9-]", "-", platform.node().split(".")[0].lower())
    if not host or not host[0].isalpha():
        host = "node-" + host
    return host[:63].rstrip("-")


def local_worker(args):
    """Compatibility entry point for the worker wizard and portable installer."""
    return local_action(args, installed_revision())


def local_action(args, revision):
    saved = machine_state()
    action = getattr(args, "action", "local")
    configuring = action in ("init", "local")
    interactive = configuring and not args.non_interactive
    preview = bool(getattr(args, "plan", False))
    check = bool(getattr(args, "check", False))
    if not configuring:
        require(
            saved or (action in ("plan", "apply") and args.profile),
            "No local profile. Run fleet init first.",
        )
    require(
        not interactive or sys.stdin.isatty() or preview,
        "Use a terminal (ssh -t) or --non-interactive",
    )

    def field(value, key, fallback):
        default = saved.get(key, fallback)
        if not value and interactive:
            value = input(f"{key.title()} [{default}]: ").strip()
        value = name(value or default, scope=key == "scope")
        require(
            value == saved.get(key, value),
            f"Saved {key} differs. Select the correct Fleet home.",
        )
        return value

    scope = field(args.scope, "scope", "personal")
    host = field(args.host, "host", default_hostname())
    profile = getattr(args, "profile", None) or saved.get("profile")
    profiles = ("worker",) if WORKER_ONLY else LOCAL_PROFILES
    if not profile:
        profile = (
            "workstation"
            if action == "init" and platform.system() == "Darwin" and not WORKER_ONLY
            else "worker"
        )
    if interactive and not WORKER_ONLY and action == "init" and not args.profile:
        profile = (
            input(f"Profile [{'/'.join(profiles)}] ({profile}): ").strip() or profile
        )
    require(profile in profiles, f"Available profiles: {', '.join(profiles)}")
    worker = profile == "worker"
    require(action != "adopt" or not worker, "Adopt preferences as the current account")
    system = platform.system()
    require(
        system == "Darwin" or profile in ("worker", "minimal"),
        "This profile requires macOS",
    )
    require(
        worker or not (getattr(args, "tailscale", False) or saved.get("node_id")),
        "Tailscale enrollment belongs to the worker profile",
    )
    switching = bool(saved and profile != saved["profile"])
    tag = "tag:" + scope.replace("_", "-")
    var = {
        k: [] if switching else list(saved.get(k, []))
        for k in ("extra_roles", "disabled_roles")
    }
    if not switching and saved.get("config_only_roles"):
        var["config_only_roles"] = list(saved["config_only_roles"])
    if getattr(args, "config_only", None) is not None:
        var["config_only_roles"] = role_list(args.config_only)
    book = getattr(args, "working_catalog", None)
    if configuring:
        customize(args, profile, {}, var, book)
    requested = list(dict.fromkeys(getattr(args, "packages", []) or []))
    tools = []
    if requested:
        known, bundles = available(profile, book)
        for key in requested:
            require(
                key in known or key in bundles,
                f"Unknown or unavailable tool or bundle: {key}",
            )
            if key not in var["extra_roles"]:
                var["extra_roles"].append(key)
            if key in var["disabled_roles"]:
                var["disabled_roles"].remove(key)
        tools = list(
            dict.fromkeys(
                member
                for key in requested
                for member in bundles.get(key, [key])
                if member not in var["disabled_roles"]
            )
        )
        require(tools, "All requested tools are disabled")
        if "config_only_roles" in var:
            var["config_only_roles"] = [
                n for n in var["config_only_roles"] if n not in tools
            ]
    if getattr(args, "profile", None) and getattr(args, "tool", None):
        raise ValueError("Choose a whole profile or one --tool")
    enroll = (
        bool(saved.get("node_id"))
        or bool(getattr(args, "tailscale", False))
        or (worker and saved.get("enroll", False))
    )
    if worker and interactive and not preview and not enroll:
        enroll = (
            input(f"Join Tailscale and enable Tailscale SSH ({tag}) [y/N]? ").lower()
            == "y"
        )
    print(
        f"Local {profile} {host} | scope {scope} | "
        + (f"Tailscale {tag}" if enroll else "keep current network and SSH"),
        flush=True,
    )
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        stage = Path(tmp)
        settings = dict(
            ansible_connection="local",
            ansible_host="127.0.0.1",
            fleet_tag=tag,
            fleet_enroll=enroll,
            **var,
        )
        if tools:
            settings["fleet_requested_packages"] = tools
        if system == "Linux":
            settings["ansible_python_interpreter"] = "/usr/bin/python3"
        groups = {
            profile + "s": {"hosts": {host: settings}},
            "scope_" + scope: {"hosts": {host: {}}},
        }
        inventory = {"all": {"children": groups}}
        write(stage / "hosts.yml", inventory)
        plan_args = dict(local=True, revision=revision, working_catalog=book)
        if (
            configuring
            or action in ("install", "plan")
            or getattr(args, "profile", None)
        ):
            play(
                "plan",
                stage,
                scope,
                host,
                tool=getattr(args, "tool", None),
                **plan_args,
            )
        if preview or action == "plan":
            return
        record = dict(host=host, scope=scope, profile=profile, **var)
        node_id = saved.get("node_id")
        if node_id:
            record["node_id"] = node_id
        elif enroll:
            record["enroll"] = True
        state = HOME / "local" / LOCAL_STATE
        if getattr(args, "no_apply", False):
            if saved.get("prepared") and not switching:
                record["prepared"] = True
            write(state, record)
            print(f"Saved {state}. Run fleet apply to install this profile.")
            return
        if interactive and input("Install on THIS machine [y/N]? ").lower() != "y":
            return
        if node_id:
            require(
                local_node_id(host, tag) == node_id,
                "Tailscale node ID changed. Verify this machine before reinstalling.",
            )
        # Bootstrap once. Status, check mode and sync never provision accounts.
        prepare = switching or not saved.get("prepared") or (enroll and not node_id)
        if (
            prepare
            and not check
            and action in ("init", "local", "apply", "install", "update")
        ):
            if worker or system == "Linux":
                bootstrap_local(
                    stage,
                    host,
                    tag,
                    enroll and not node_id,
                    sys.stdin.isatty() and not getattr(args, "non_interactive", False),
                    minimal=not worker,
                )
            if enroll:
                node_id = node_id or local_node_id(host, tag)
                record.pop("enroll", None)
                record["node_id"] = node_id
        if node_id:
            settings["fleet_node_id"] = node_id
            write(stage / "hosts.yml", inventory)

        operation = "apply" if configuring or action == "install" else action
        # A single named bundle is one Ansible run, including its managed files.
        targets = requested if len(requested) == 1 else tools
        for tool in targets or [getattr(args, "tool", None)]:
            play(
                operation,
                stage,
                scope,
                host,
                check=check,
                ask=getattr(args, "ask_become_pass", False),
                secret=getattr(args, "become_password_file", None),
                tool=tool,
                **plan_args,
            )
        if not check and action not in ("status", "doctor", "sync", "adopt"):
            record["prepared"] = True
            write(state, record)
            print(f"Saved local profile in {state}")
        if node_id:
            print(
                f"Verify {host} ({tag}) on the controller before pinning node ID {node_id}"
            )


def installer(revision=None, *, full=False):
    """Package only explicitly declared code, profiles and role files."""
    require(not full or not WORKER_ONLY, "Install the full Fleet distribution first")
    files = [
        "fleet",
        "ansible.cfg",
        "requirements-controller.lock",
        "scripts/fleet.py",
        "scripts/installation.py",
        "scripts/arguments.py",
        "scripts/catalog.py",
        "scripts/published.py",
        "bootstrap/worker-header.sh",
        "bootstrap/runtime.sh",
        "bootstrap/linux.sh",
        "bootstrap/macos.sh",
        "bootstrap/join.sh",
        "plugins/filter/selection.py",
        "playbooks/plan.yml",
        "playbooks/site.yml",
        "playbooks/doctor.yml",
        "playbooks/update.yml",
        "playbooks/tasks/preflight.yml",
        "playbooks/tasks/paths.yml",
        "playbooks/tasks/install.yml",
        "playbooks/tasks/verify.yml",
        "playbooks/tasks/preferences.yml",
        "playbooks/library/fleet_preferences.py",
        "playbooks/group_vars/all.yml",
        "playbooks/group_vars/workers.yml",
    ]
    if revision and (ROOT / "FLEET_SOURCE").is_file():
        files.append("FLEET_SOURCE")
    if full:
        files.extend(
            f"playbooks/group_vars/{p}s.yml" for p in LOCAL_PROFILES if p != "worker"
        )
    for role in ("common", "network_check", "tool"):
        files.append(f"roles/{role}/tasks/main.yml")
    source = registry()
    included = {
        role: spec
        for role, spec in source["NATIVE"].items()
        if full or spec.get("worker")
    }
    for role, spec in included.items():
        files.append(f"roles/{role}/module.yml")
        if spec.get("tasks"):
            files.append(f"roles/{role}/tasks/main.yml")
        sources = list(spec.get("preferences", {}).values())
        if full and "desktop_preferences" in spec:
            files.append(f"roles/{role}/desktop.yml")
            sources.extend(spec["desktop_preferences"].values())
        for src in dict.fromkeys(sources):
            files.append(f"roles/{role}/files/{src}")
    data = io.BytesIO()
    header = ROOT / "bootstrap/worker-header.sh"
    require(header.resolve() == header, "Unexpected installer link")
    with tarfile.open(fileobj=data, mode="w") as tar:
        book = working_catalog() if revision is None else None
        if book is None:
            book = source["SHARED"]
        if not full:
            book = {
                "apps": {},
                "bundles": {
                    k: v
                    for k, v in book["bundles"].items()
                    if all(x in included for x in v)
                },
            }
        if book["apps"] or book["bundles"]:
            raw = yaml.safe_dump(book, sort_keys=False, explicit_start=True).encode()
            info = tarfile.TarInfo("catalog.yml")
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
        if revision:
            info = tarfile.TarInfo("FLEET_REVISION")
            info.size = len(revision)
            tar.addfile(info, io.BytesIO(revision.encode("ascii")))
        for filename in files:
            src = ROOT / filename
            require(
                src.is_file() and src.resolve() == src,
                f"Unexpected installer source: {filename}",
            )
            info = tarfile.TarInfo(filename)
            info.size = src.stat().st_size
            with src.open("rb") as stream:
                tar.addfile(info, stream)
    dest = private(
        HOME
        / ("bundles" if revision else "previews")
        / ("fleet.sh" if full else "fleet-worker.sh")
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    template = header.read_bytes()
    marker = b"\n__FLEET_PAYLOAD__\n"
    require(template.count(marker) == 1, "Invalid installer template")
    payload = base64.encodebytes(gzip.compress(data.getvalue(), mtime=0))
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as output:
        output.write(template.replace(marker, b"\n" + payload))
        os.fchmod(output.fileno(), 0o700)
    os.replace(output.name, dest)
    print(hashlib.sha256(dest.read_bytes()).hexdigest(), dest)
    return dest


def bundle(host, scope, tag, revision=None):
    require(re.fullmatch(r"tag:[a-z][a-z0-9-]*", tag), "Invalid tag")
    out = private(HOME / ("bundles" if revision else "previews") / scope)
    out.mkdir(parents=True, exist_ok=True)
    dst = out / f"{host}.tar.gz"
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        tree = Path(tmp)
        (tree / "identity").write_text(host + "\n" + tag + "\n")
        for filename in ["linux.sh", "macos.sh", "join.sh", "cloud-init.example.yml"]:
            src = ROOT / "bootstrap" / filename
            require(src.is_file() and not src.is_symlink(), "Invalid bundle file")
            shutil.copy(src, tree / filename)
        with tarfile.open(tree / "bootstrap.tar.gz", "w:gz") as tar:
            for file in sorted(tree.iterdir()):
                if file.name != "bootstrap.tar.gz":
                    tar.add(file, arcname=file.name, recursive=False)
        os.replace(tree / "bootstrap.tar.gz", dst)
    print(hashlib.sha256(dst.read_bytes()).hexdigest(), dst)


def targets(args, scope):
    directory = private(HOME / "inventories" / scope)
    inventory = read(directory / "hosts.yml", {"all": {"children": {}}})
    groups = inventory["all"]["children"]
    hosts = members(groups)
    if args.action == "list":
        for host, profile in sorted(hosts.items()):
            print(host, profile)
        return
    if args.action == "init":
        name(args.host)
        initialize(args, directory, inventory)
        return
    if getattr(args, "all", False):
        require(not args.host, "Select a name or --all")
        selected = sorted(hosts)
        target = ",".join(selected)
    elif getattr(args, "group", None):
        require(not args.host, "Select a name or group")
        target = args.group
        if target not in {p + "s" for p in PROFILES}:
            name(target, scope=True)
            require(
                not target.startswith("scope_") and target not in hosts,
                "Reserved group name",
            )
        selected = list(groups.get(target, {}).get("hosts", {}))
        require(all(h in hosts for h in selected), "Group contains unregistered host")
        target = ",".join(selected)
    else:
        target = name(args.host)
        require(target in hosts, "Host not found in scope")
        selected = [target]
    require(selected, f"Empty target group in {scope}")
    if args.action in ACTIONS:
        for host in selected:
            name(host)
            if args.action != "plan" and hosts[host] != "controller":
                require(
                    read(directory / "host_vars" / f"{host}.yml", {}).get(
                        "fleet_node_id"
                    ),
                    f"Pin verified Tailscale node ID for {host} first",
                )
        return directory, scope, target
    require(hosts[target] != "controller", "Remote host required")
    if args.action == "bundle":
        require(hosts[target] == "worker", "Worker required")
        tag = read(directory / "group_vars" / f"scope_{scope}.yml")["fleet_tag"]
        return target, scope, tag
    path = directory / "host_vars" / f"{target}.yml"
    var = read(path, {})
    require(re.fullmatch("[a-zA-Z0-9_-]+", args.node_id), "Invalid node ID")
    require(
        var.get("fleet_node_id", args.node_id) == args.node_id,
        "Existing pin differs. Verify replacement manually.",
    )
    var["fleet_node_id"] = args.node_id
    write(path, var)


def dispatch(args, jobs, revision):
    """Run the entire batch with the same code, roles, files and revision."""
    if args.action == "installer":
        return installer(revision, full=args.full)
    if args.action == "bundle":
        return bundle(*jobs[0], revision=revision)
    failure = None
    book = working_catalog() if args.action == "plan" else None
    for job in jobs:
        try:
            play(
                args.action,
                *job,
                args.check,
                args.ask_become_pass,
                args.become_password_file,
                revision=revision,
                tool=args.tool,
                working_catalog=book,
            )
        except subprocess.CalledProcessError as error:
            if args.action not in ("sync", "status"):
                raise
            failure = error
    if failure:
        raise failure


def validate_origin(url):
    """Keep passwords and authorization parameters out of the saved source."""
    parsed = urlsplit(url)
    require(
        not any(c.isspace() for c in url)
        and parsed.password is None
        and not parsed.query
        and not parsed.fragment
        and (
            Path(url).is_absolute()
            or (
                parsed.scheme in ("https", "ssh")
                and parsed.hostname
                and (parsed.scheme == "ssh" or parsed.username is None)
            )
            or re.fullmatch(r"git@[a-zA-Z0-9._-]+:[a-zA-Z0-9_./-]+", url)
        ),
        "Expected a trusted SSH or HTTPS Git URL without credentials, or an absolute path",
    )
    return url


def origin():
    if INSTALLED:
        if "FLEET_ORIGIN" in os.environ:
            return validate_origin(os.environ["FLEET_ORIGIN"])
        url = read(HOME / "local/source.yml", {}).get("origin")
        if url:
            return validate_origin(url)
        default = ROOT / "FLEET_SOURCE"
        if installed_revision() and default.is_file():
            require(default.resolve() == default, "Unexpected source link")
            return validate_origin(default.read_text().strip())
    return None


@contextmanager
def published():
    if __package__:
        from .published import snapshot
    else:
        from published import snapshot
    url = origin()
    require(
        url or not INSTALLED, "Set a trusted Git source with fleet source URL first."
    )
    with snapshot(ROOT, url) as (source, revision):
        release = runpy.run_path(str(source / "scripts/fleet.py"))
        require(
            "dispatch" in release,
            "origin/master does not support pinned deployments yet",
        )
        yield release, revision


def install_cli(args):
    if args.action == "self-install" and args.local:
        artifact = installer(full=True)
    else:
        with published() as (release, revision):
            if args.action == "upgrade" and installed_revision() == revision:
                print("Fleet is up to date.")
                return
            require(
                "local_action" in release,
                "The published version cannot install a persistent CLI",
            )
            artifact = release["installer"](revision, full=not WORKER_ONLY)
    subprocess.run(["/bin/bash", str(artifact), "--install-only"], check=True)
    if args.action == "self-install" and not INSTALLED and (ROOT / ".git").exists():
        link_repository(ROOT)
    if (
        args.action == "self-install"
        and not args.local
        and not INSTALLED
        and not (HOME / "local/source.yml").exists()
    ):
        url = subprocess.check_output(
            ["git", "remote", "get-url", "origin"], cwd=ROOT, text=True
        ).strip()
        try:
            validate_origin(url)
        except ValueError:
            print(
                "Source not saved. Use fleet source with a trusted Git URL without credentials."
            )
        else:
            write(HOME / "local/source.yml", {"origin": url})


def manage_machine(args):
    # First install is self-contained. Sync always needs a published revision.
    revision = installed_revision()
    if getattr(args, "installed", False):
        require(
            revision,
            "No published release is installed. A preview cannot be synchronized.",
        )
        print(f"Installed release: {revision}", flush=True)
    elif args.action in ("sync", "update") or (
        args.action in ("apply", "install", "status") and INSTALLED and origin()
    ):
        with published() as (release, sha):
            require(
                "local_action" in release,
                "origin/master does not support local profiles yet",
            )
            if WORKER_ONLY:
                require(
                    machine_state().get("profile", "worker") == "worker"
                    and getattr(args, "profile", None) in (None, "worker"),
                    "Worker edition only",
                )
            return release["local_action"](args, sha)
    else:
        args.working_catalog = working_catalog()
        if args.working_catalog is not None:
            # A modified checkout must never be stamped as a published revision.
            revision = None
        print(
            (
                f"Installed release: {revision}"
                if revision
                else "Local preview (not published)"
            ),
            flush=True,
        )
    return local_action(args, revision)


def parse_args():
    if __package__:
        from .arguments import parse_args as parse
    else:
        from arguments import parse_args as parse
    return parse(LOCAL_PROFILES, ACTIONS, installed_revision())


def run(args):
    if INSTALLED and args.action in ("repo", "apps", "bundles"):
        legacy = HOME / "local/catalog.yml"
        if legacy.is_file():
            print(
                f"Legacy catalog {legacy} is inactive. Review its entries before "
                "copying any of them to the repository's catalog.yml.",
                file=sys.stderr,
            )
    if args.action == "repo":
        return repo_command(args)
    if args.action in ("apps", "bundles"):
        return catalog.manage(args, repository(), HOME, registry())
    if args.action in ("upgrade", "self-install"):
        return install_cli(args)
    if args.action == "source":
        require(INSTALLED, "Run fleet source from the installed CLI")
        write(HOME / "local/source.yml", {"origin": validate_origin(args.url)})
        print("Saved trusted Git source for origin/master")
        return
    if args.action == "profiles":
        for key in (("worker",) if WORKER_ONLY else LOCAL_PROFILES):
            profile = yaml.safe_load(
                (ROOT / "playbooks/group_vars" / f"{key}s.yml").read_text()
            )
            print(f"{key:14}", *profile["profile_roles"])
        return
    if args.action == "profile":
        saved = machine_state()
        require(saved, "No local profile. Run fleet init first.")
        print(yaml.safe_dump(saved, sort_keys=False), end="")
        return
    if args.action == "tools":
        tools, _ = available(args.profile, working_catalog())
        for key, spec in tools.items():
            mac_only = not spec.get("apt") and (spec.get("brew") or spec.get("cask"))
            platforms = "macOS" if mac_only else "macOS/Linux"
            paths = dict(spec.get("preferences", {}))
            if args.profile != "worker":
                paths.update(spec.get("desktop_preferences", {}))
            print(f"{key:24} {platforms:12}", *paths)
        return
    if args.action in ("local", "install", "adopt"):
        return manage_machine(args)
    if args.action == "init":
        if not (args.host or args.remote):
            require(
                not (args.group or args.user or args.edit),
                "Use a named host or --remote for inventory options",
            )
            args.host = args.name
            return manage_machine(args)
        require(
            not (
                args.name
                or args.plan
                or args.no_apply
                or args.tailscale
                or args.config_only is not None
            ),
            "Local option on inventory init",
        )
        if not args.non_interactive:
            args.scope = args.scope or input("Scope (e.g. personal): ").strip()
            args.host = args.host or input("Host: ").strip()
    if args.action in ACTIONS:
        if not (args.host or args.group or args.scope or getattr(args, "all", False)):
            return manage_machine(args)
        require(
            not (getattr(args, "profile", None) or getattr(args, "installed", False)),
            "--profile and --installed apply only to this machine",
        )
        if args.action == "status" and not args.host and not args.group:
            args.all = True

    if args.action == "installer":
        jobs = []
    else:
        if getattr(args, "all", False) and args.scope is None:
            folders = private(HOME / "inventories").glob("*/hosts.yml")
            scopes = sorted(name(p.parent.name, scope=True) for p in folders)
            require(scopes, "No inventories to synchronize")
        else:
            require(args.scope, "Specify --scope or --all")
            scopes = [name(args.scope, scope=True)]
        jobs = [targets(args, scope) for scope in scopes]
        if args.action in ("init", "list", "pin"):
            return
    if args.action == "plan" or getattr(args, "local", False):
        print("Local preview (working tree)", flush=True)
        return dispatch(args, jobs, None)
    with published() as (release, revision):
        require(
            not getattr(args, "tool", None)
            or "registry" in release
            or "modules" in release,
            "origin/master does not support --tool. Refusing to run the full profile.",
        )
        return release["dispatch"](args, jobs, revision)


def main():
    os.umask(0o077)
    args = parse_args()
    if getattr(args, "become_password_file", None):
        password = Path(args.become_password_file).expanduser().resolve()
        require(
            not password.is_relative_to(ROOT),
            "Keep the become password outside the checkout",
        )
        args.become_password_file = str(password)
    with lock():
        return run(args)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        sys.exit(e.returncode)
    except (
        OSError,
        ValueError,
        KeyError,
        yaml.YAMLError,
        EOFError,
        AnsibleFilterError,
    ) as e:
        sys.exit(f"fleet: {e}")

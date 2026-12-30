"""One catalog for plans, execution, the CLI wizard and portable workers."""

from pathlib import Path
import re

import yaml
from ansible.errors import AnsibleFilterError


def require(ok, message):
    if not ok:
        raise AnsibleFilterError(message)


def catalog(root):
    modules = {}
    owners = set()
    for path in sorted((root / "roles").glob("*/module.yml")):
        name = path.parent.name
        require(
            re.fullmatch(r"[a-z][a-z0-9_]*", name)
            and name not in ("shell", "desktop", "tool", "common", "network_check")
            and path.resolve() == path,
            f"Invalid module path: {path}",
        )
        spec = yaml.safe_load(path.read_text())
        require(
            isinstance(spec, dict)
            and any(
                spec.get(k) for k in ("apt", "brew", "cask", "tasks", "preferences")
            ),
            f"Missing installer for {name}",
        )
        require(
            all(
                isinstance(spec.get(key, False), bool)
                for key in ("worker", "tasks", "agent")
            ),
            f"Expected boolean module flags for {name}",
        )
        require(
            not (spec.get("cask") and spec.get("worker")),
            f"GUI module on worker: {name}",
        )
        # A desktop can replace a portable default and own additional files.
        # The headless archive contains neither this manifest nor its files.
        desktop = path.with_name("desktop.yml")
        require("desktop_preferences" not in spec, "Use a separate desktop.yml")
        if desktop.exists():
            require(
                desktop.is_file() and desktop.resolve() == desktop,
                "Invalid desktop manifest",
            )
            spec["desktop_preferences"] = yaml.safe_load(desktop.read_text())
        common = spec.get("preferences", {})
        personal = spec.get("desktop_preferences", {})
        require(
            isinstance(common, dict) and isinstance(personal, dict),
            f"Invalid preferences for {name}",
        )
        for dest, src in [*common.items(), *personal.items()]:
            require(
                isinstance(src, str)
                and isinstance(dest, str)
                and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", src)
                and re.fullmatch(
                    r"(?:\.|zshrc/)[a-zA-Z0-9_-]+(?:[./][a-zA-Z0-9_-]+)*", dest
                ),
                f"Invalid preference path for {name}",
            )
            require(dest not in owners, f"Duplicate owner of {dest}")
            source = path.parent / "files" / src
            require(
                source.is_file() and source.resolve() == source,
                f"Invalid module file: {source}",
            )
        owners.update(common)
        owners.update(personal)
        modules[name] = spec
    return modules


ROOT = Path(__file__).resolve().parents[2]
NATIVE = catalog(ROOT)
BASE = ("common", "network_check")
SHELL = ("zsh", "tmux", "fzf", "direnv", "bat", "zoxide", "starship", "antidote")
RESERVED = {*BASE, "desktop", "shell", "tool"}


def load_catalog(path):
    require(not path.is_symlink(), "Refusing a linked catalog")
    if not path.exists():
        return {}
    require(path.is_file() and path.resolve() == path, "Unexpected catalog path")
    return yaml.safe_load(path.read_text())


def validate_catalog(data, native=NATIVE):
    """Validate a complete catalog. A recipe names one package, never tasks."""
    apps, bundles = {}, {}
    require(
        isinstance(data, dict) and data.keys() <= {"apps", "bundles"},
        "Expected a catalog containing apps and bundles",
    )
    for section, items in (("apps", apps), ("bundles", bundles)):
        entries = data.get(section, {})
        require(isinstance(entries, dict), f"Invalid {section} mapping")
        for key, value in entries.items():
            require(
                isinstance(key, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,62}", key),
                f"Invalid catalog name: {key}",
            )
            require(
                key not in RESERVED
                and key not in native
                and key not in apps
                and key not in bundles,
                f"Duplicate or reserved catalog name: {key}",
            )
            items[key] = value
    for key, spec in apps.items():
        require(
            isinstance(spec, dict) and set(spec) in ({"brew"}, {"cask"}),
            f"Expected one brew or cask token for {key}",
        )
        token = next(iter(spec.values()))
        require(
            isinstance(token, str)
            and re.fullmatch(
                r"(?:[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9@+._-]*",
                token,
            ),
            f"Invalid Homebrew token for {key}",
        )
    for key, names in bundles.items():
        require(
            isinstance(names, list)
            and names
            and all(isinstance(n, str) and (n in native or n in apps) for n in names),
            f"Bundle {key} needs a nonempty list of known tools (no nested bundles)",
        )
        require(len(names) == len(set(names)), f"Repeated tool in bundle {key}")
    return {"apps": apps, "bundles": bundles}


SHARED = validate_catalog(load_catalog(ROOT / "catalog.yml"))
MODULES = {**NATIVE, **SHARED["apps"]}
ORDER = (*BASE, *MODULES)
AGENTS = tuple(n for n, spec in MODULES.items() if spec.get("agent"))


def selection(
    groups,
    layers,
    disabled,
    allowed,
    tool=None,
    desktop_casks=None,
    working_catalog=None,
    config_only=None,
):
    """Expand legacy presets before exclusions and policy, then narrow to a tool."""
    profiles = set(groups) & {"controllers", "workers", "workstations", "minimals"}
    scopes = [g[6:] for g in groups if g.startswith("scope_")]
    require(
        len(profiles) == len(scopes) == 1, "Expected exactly one profile and one scope"
    )
    worker = "workers" in profiles
    workstation = "workstations" in profiles
    book = SHARED if working_catalog is None else validate_catalog(working_catalog)
    modules = {**NATIVE, **book["apps"]}
    bundles = book["bundles"]
    order = (*BASE, *modules)
    require(
        tool is None or tool in modules or tool in bundles,
        f"Unknown tool or bundle: {tool}",
    )
    if desktop_casks is None:
        legacy = ["ghostty"]
    else:
        gui = {spec["cask"]: n for n, spec in modules.items() if "cask" in spec}
        require(
            isinstance(desktop_casks, list)
            and all(isinstance(n, str) and n in gui for n in desktop_casks),
            "Unknown fleet_desktop_casks entry. Use a named module.",
        )
        legacy = [gui[c] for c in desktop_casks]

    def expand(names):
        require(
            isinstance(names, list)
            and all(
                isinstance(n, str) and n in (*order, *bundles, "shell", "desktop")
                for n in names
            ),
            f"Invalid module list. Available: {', '.join((*order, *bundles))}",
        )
        result = set()
        for name in names:
            if name == "shell":
                result.update(SHELL)
            elif name == "desktop":
                result.update(legacy)
            elif name in bundles:
                result.update(bundles[name])
            else:
                result.add(name)
        return result

    # An explicit legacy list replaces only the old desktop default.
    if (
        desktop_casks is not None
        and not worker
        and "ghostty" in layers.get("profile", [])
    ):
        layers = dict(
            layers,
            profile=["desktop" if x == "ghostty" else x for x in layers["profile"]],
        )
    expanded = {key: expand(names) for key, names in layers.items()}
    if config_only is not None:
        require(
            isinstance(config_only, list)
            and all(
                isinstance(n, str)
                and n in modules
                and (
                    modules[n].get("preferences")
                    or modules[n].get("desktop_preferences")
                )
                for n in config_only
            ),
            "Expected individual tools with managed preferences for --config-only",
        )
        require(
            not config_only or workstation or "controllers" in profiles,
            "--config-only requires a desktop profile",
        )
        expanded["config_only"] = set(config_only)
    excluded = expand(disabled)
    selected = set().union(*expanded.values()) - excluded
    require(set(BASE) <= selected, "Mandatory infrastructure disabled")
    require(selected <= set(order), "Unavailable module in this installer")
    require(
        allowed is None or selected <= expand(allowed), "Module denied by scope policy"
    )
    require(
        not worker or all(modules[n].get("worker") for n in selected.difference(BASE)),
        "Desktop module on a headless worker",
    )
    require(not worker or selected.intersection(AGENTS), "Worker needs an agent")
    require(not worker or {"git", "t3code"} <= selected, "Workers need Git and T3 Code")
    require(
        "controllers" not in profiles or not selected.intersection(AGENTS),
        "Controller cannot host agents",
    )
    require(
        not {"docker", "docker_desktop"} <= selected, "Select one Docker distribution"
    )
    requested = expand([tool]) if tool else selected
    chosen = [n for n in order if n in selected and n in requested]
    return dict(
        worker=worker,
        minimal="minimals" in profiles,
        workstation=workstation,
        remote=worker or workstation,
        scope=scopes[0],
        roles=chosen,
        config_only=[n for n in chosen if n in expanded.get("config_only", set())],
        sources={n: [k for k, names in expanded.items() if n in names] for n in chosen},
        disabled=sorted(excluded),
        agents=[n for n in chosen if n in AGENTS],
        tool=tool,
        skip=not chosen,
        apps={n: book["apps"][n] for n in chosen if n in book["apps"]},
        # On Linux the old shell preset did not install macOS-only additions.
        preset_only=[
            n
            for n in chosen
            if n in SHELL
            and not tool
            and not any(n in names for names in layers.values())
        ],
    )


def platform_plan(fleet, system):
    """Turn selected modules into OS packages, custom tasks and owned paths."""
    mac = system == "Darwin"
    result = dict(
        apt=[],
        brew=[],
        cask=[],
        tasks=[],
        commands=[],
        apps=[],
        preferences={},
        directories=[],
        seeds=[],
    )
    for name in fleet["roles"]:
        if name in BASE:
            continue
        spec = fleet["apps"][name] if name in fleet.get("apps", {}) else MODULES[name]
        if not mac and not spec.get("apt") and (spec.get("brew") or spec.get("cask")):
            if name in fleet["preset_only"]:
                continue
            raise AnsibleFilterError(f"{name} requires macOS")
        prefs = dict(spec.get("preferences", {}))
        if mac and not fleet["worker"]:
            prefs.update(spec.get("desktop_preferences", {}))
        for dest, src in prefs.items():
            result["preferences"][dest] = f"roles/{name}/files/{src}"
            for parent in reversed(Path(dest).parents):
                if str(parent) != "." and str(parent) not in result["directories"]:
                    result["directories"].append(str(parent))
        if name in fleet.get("config_only", []):
            continue
        for kind in (("brew", "cask") if mac else ("apt",)):
            if kind in spec:
                result[kind].append(spec[kind])
        if spec.get("tasks"):
            result["tasks"].append(name)
        command = spec.get("command")
        if not mac:
            command = spec.get("linux_command", command)
        if fleet["worker"]:
            command = spec.get("worker_command", command)
        if command:
            result["commands"].append(command)
        if mac and spec.get("app"):
            result["apps"].append(spec["app"])
        result["seeds"].extend(spec.get("seed_paths", []))
        if mac:
            result["seeds"].extend(spec.get("mac_seed_paths", []))
        if fleet["worker"]:
            result["directories"].extend(spec.get("worker_directories", []))
    return result


class FilterModule:
    def filters(self):
        return {"fleet_selection": selection, "fleet_platform_plan": platform_plan}

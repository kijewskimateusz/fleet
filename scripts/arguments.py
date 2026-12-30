"""Argument definitions for local and inventory operations."""

import argparse


def auth_flags(parser):
    auth = parser.add_mutually_exclusive_group()
    auth.add_argument("--ask-become-pass", action="store_true")
    auth.add_argument("--become-password-file")


def catalog_commands(commands):
    repo = commands.add_parser(
        "repo", help="Show or set the local Git checkout for apps and bundles"
    )
    location = repo.add_mutually_exclusive_group()
    location.add_argument("path", nargs="?", help="Path to a Fleet Git checkout")
    location.add_argument(
        "--detach", action="store_true", help="Use the packaged catalog read-only"
    )
    apps = commands.add_parser(
        "apps", help="Manage Homebrew definitions in the repository catalog"
    )
    app = apps.add_subparsers(dest="operation")
    app.add_parser("list", help="List registered Homebrew packages")
    add = app.add_parser(
        "add", help="Register NAME --cask [TOKEN] or NAME --brew [TOKEN]"
    )
    add.add_argument("name")
    kind = add.add_mutually_exclusive_group(required=True)
    for flag in ("brew", "cask"):
        kind.add_argument(
            "--" + flag,
            nargs="?",
            const="",
            metavar="TOKEN",
            help="Defaults to the app name",
        )
    app.add_parser("remove", help="Forget an unused custom definition").add_argument(
        "name"
    )

    bundles = commands.add_parser(
        "bundles", help="Manage named sets in the repository catalog"
    )
    bundle = bundles.add_subparsers(dest="operation")
    bundle.add_parser("list", help="List named sets")
    for action, description in {
        "create": "Create a bundle from existing tool names",
        "add": "Add tools to an existing bundle",
        "remove": "Remove tools from a bundle without uninstalling them",
        "show": "Show the tools in a bundle",
        "delete": "Delete an unused bundle without uninstalling its tools",
    }.items():
        sub = bundle.add_parser(action, help=description)
        sub.add_argument("name")
        if action in ("create", "add", "remove"):
            sub.add_argument("members", nargs="+", help="Tool names")


def parse_args(profiles, actions, revision):
    parser = argparse.ArgumentParser(
        prog="fleet",
        description="Manage this machine by default. Specify a host, group or --all for inventory operations.",
        epilog="Start with fleet init. Use fleet COMMAND --help for options.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"Fleet {revision or 'local preview'}",
    )
    commands = parser.add_subparsers(dest="action", required=True)
    catalog_commands(commands)
    commands.add_parser(
        "profiles", help="Show local profiles and their default modules"
    )
    commands.add_parser("profile", help="Show this machine's saved choices")
    commands.add_parser(
        "source", help="Set the trusted deployment repository"
    ).add_argument("url")
    commands.add_parser(
        "self-install", help="Install the full CLI for this user"
    ).add_argument(
        "--local",
        action="store_true",
        help="Install a local-only preview of this checkout",
    )
    commands.add_parser("upgrade", help="Replace Fleet with the latest published CLI")
    adopt = commands.add_parser(
        "adopt",
        help="Record matching local preferences without installing packages or changing files",
    )
    adopt.add_argument("--check", action="store_true")
    adopt.set_defaults(host=None, scope=None, profile=None)
    packages = commands.add_parser(
        "install", help="Install tools or bundles and add them to the local profile"
    )
    packages.add_argument("packages", nargs="+")
    packages.add_argument("--check", action="store_true")
    packages.add_argument(
        "--installed", action="store_true", help="Use the installed published revision"
    )
    packages.set_defaults(host=None, scope=None)
    auth_flags(packages)
    commands.add_parser("tools", help="List tool modules").add_argument(
        "--profile", choices=profiles
    )
    build = commands.add_parser(
        "installer", help="Build a portable installer from origin/master"
    )
    build.add_argument(
        "--full", action="store_true", help="Include all profiles and GUI modules"
    )
    build.add_argument(
        "--local",
        action="store_true",
        help="Build a working-tree preview under previews/",
    )
    help_text = {
        "list": "List hosts in one inventory scope",
        "pin": "Pin the verified Tailscale identity of a remote host",
        "bundle": "Prepare a remote worker bootstrap archive",
        "init": "Configure this machine or register a named inventory host",
        "local": "Run the local setup wizard",
        "apply": "Apply the profile and seed missing files",
        "update": "Upgrade selected packages using the published definitions",
        "doctor": "Check the environment and installed tools",
        "status": "Compare managed preferences without writing changes",
        "sync": "Apply published preferences without package changes",
        "plan": "Preview roles without contacting any hosts",
    }
    for act in ("init", "local", "list", "pin", "bundle", *actions):
        p = commands.add_parser(act, help=help_text.get(act))
        p.add_argument(
            "--scope",
            required=act in ("list", "pin", "bundle"),
            help="Inventory scope, e.g. personal or client_a",
        )
        if act != "list":
            p.add_argument(
                "host", nargs="?" if act in (*actions, "init", "local") else None
            )
        if act == "init":
            p.add_argument("--name", help="Name of this machine (no SSH)")
            p.add_argument(
                "--remote", action="store_true", help="Open the inventory wizard"
            )
            p.add_argument("--user", help="Remote macOS user")
            p.add_argument("--group", help="Add a remote inventory host to this group")
            p.add_argument("--edit", action="store_true")
            p.add_argument(
                "--config-only",
                help="Local desktop tools to manage without installing their packages (CSV)",
            )
        if act in ("init", "local", "plan", "apply"):
            p.add_argument("--profile", choices=profiles)
        if act in ("local", "init"):
            p.add_argument(
                "--plan",
                action="store_true",
                help="Preview without installing or saving",
            )
            p.add_argument(
                "--no-apply", action="store_true", help="Save the local profile only"
            )
            p.add_argument(
                "--tailscale", action="store_true", help="Enroll a worker in Tailscale"
            )
            p.add_argument("--non-interactive", action="store_true")
            p.add_argument("--with", dest="enable")
            p.add_argument("--without", dest="disable")
        if act == "pin":
            p.add_argument("--node-id", required=True)
        if act == "bundle":
            p.add_argument(
                "--local",
                action="store_true",
                help="Build a working-tree preview under previews/",
            )
        if act in actions:
            selection = p.add_mutually_exclusive_group()
            selection.add_argument(
                "--group", help="Profile group or named inventory group"
            )
            p.add_argument(
                "--tool", help="Limit this operation to one configured tool or bundle"
            )
            if act in ("sync", "status"):
                selection.add_argument(
                    "--all",
                    action="store_true",
                    help="All inventory hosts in this scope or all inventories",
                )
            if act in ("sync", "update", "status", "apply"):
                p.add_argument(
                    "--installed",
                    action="store_true",
                    help="Use the installed published revision locally",
                )
            p.add_argument("--check", action="store_true")
            auth_flags(p)
    return parser.parse_args()

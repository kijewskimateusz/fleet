import base64
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import yaml
from ansible.errors import AnsibleFilterError
from plugins.filter.selection import (
    NATIVE,
    ORDER,
    MODULES,
    SHELL,
    platform_plan,
    selection,
)
from playbooks.library.fleet_preferences import MANAGED
from scripts import fleet
from scripts.stow_migrate import detach, inspect, restore

ROOT = Path(__file__).resolve().parents[1]


class Selection(unittest.TestCase):
    def resolve(
        self, groups=("workers", "scope_lab"), extras=(), disabled=(), allowed=ORDER
    ):
        return selection(
            groups,
            dict(
                base=["common", "network_check"],
                profile=["git", "codex", "t3code"],
                scope=["git", "devbox"],
                host=list(extras),
            ),
            list(disabled),
            list(allowed),
        )

    def test_order_and_exclusions(self):
        plan = self.resolve(extras=["shell", "git"], disabled=["devbox"])
        self.assertEqual(
            set(plan["roles"]),
            {"common", "network_check", "git", "codex", "t3code", *SHELL},
        )
        self.assertEqual(plan["sources"]["git"], ["profile", "scope", "host"])
        linux = platform_plan(plan, "Linux")
        self.assertNotIn(".config/starship.toml", linux["preferences"])
        self.assertEqual(
            linux["apt"], ["bat", "direnv", "fzf", "git", "tmux", "zoxide", "zsh"]
        )

    def test_reject_invalid(self):
        for values in [
            dict(groups=["workers"]),
            dict(groups=["controllers", "workers", "scope_lab"]),
            dict(groups=["workers", "scope_a", "scope_b"]),
            dict(extras=["desktop"]),
            dict(extras=["ghostty"]),
            dict(extras=["kitty"]),
            dict(extras=["aerospace"]),
            dict(extras=["unknown"]),
            dict(disabled=["git"]),
            dict(disabled=["common"]),
            dict(disabled=["codex"]),
            dict(allowed=["common"]),
        ]:
            with self.subTest(values=values), self.assertRaises(AnsibleFilterError):
                self.resolve(**values)

    def test_module_sources_and_preference_ownership(self):
        paths = set()
        for name, spec in MODULES.items():
            directory = ROOT / "roles" / name
            self.assertEqual(
                bool(spec.get("tasks")), (directory / "tasks/main.yml").is_file()
            )
            prefs = dict(spec.get("preferences", {}))
            prefs.update(spec.get("desktop_preferences", {}))
            for dest, src in prefs.items():
                self.assertNotIn(dest, paths)
                self.assertTrue((directory / "files" / src).is_file())
                paths.add(dest)
        self.assertEqual(paths, MANAGED)

    def test_controller_can_manage_settings_separately_from_packages(self):
        layers = {
            "base": ["common", "network_check"],
            "profile": ["git", "zsh", "tmux"],
        }
        only = ["aerospace", "kitty", "tmux", "git"]
        plan = selection(
            ["controllers", "scope_lab"], layers, [], None, config_only=only
        )
        settings = platform_plan(plan, "Darwin")
        self.assertEqual(settings["brew"], ["zsh"])
        self.assertEqual(settings["cask"], [])
        self.assertEqual(settings["apps"], [])
        self.assertEqual(settings["tasks"], ["zsh"])
        self.assertEqual(
            settings["preferences"][".tmux.conf"], "roles/tmux/files/desktop.conf"
        )
        self.assertIn(".config/kitty/kitty.conf", settings["preferences"])
        self.assertIn("zshrc/keybindings.zsh", settings["preferences"])
        self.assertNotIn(".gitconfig", settings["seeds"])
        for invalid in [["codex"], ["common"], ["unknown"]]:
            with self.assertRaises(AnsibleFilterError):
                selection(
                    ["controllers", "scope_lab"], layers, [], None, config_only=invalid
                )
        with self.assertRaises(AnsibleFilterError):
            selection(
                ["controllers", "scope_lab"],
                layers,
                [],
                ["common", "network_check", "git", "zsh", "tmux"],
                config_only=only,
            )
        worker_plan = platform_plan(self.resolve(extras=["zsh", "tmux"]), "Darwin")
        self.assertEqual(
            worker_plan["preferences"],
            {
                ".zshrc": "roles/zsh/files/zshrc",
                ".tmux.conf": "roles/tmux/files/tmux.conf",
            },
        )

    def test_select_individual_desktop_modules(self):
        groups = ["controllers", "scope_personal"]
        layers = dict(
            base=["common", "network_check"],
            profile=["ghostty", "kitty", "aerospace", "tmux"],
        )
        for name, cask, paths in [
            ("ghostty", "ghostty", {".config/ghostty/config"}),
            (
                "kitty",
                "kitty",
                {".config/kitty/kitty.conf", ".config/kitty/current-theme.conf"},
            ),
            ("aerospace", "nikitabobko/tap/aerospace", {".aerospace.toml"}),
        ]:
            with self.subTest(name=name):
                result = selection(groups, layers, [], None, name)
                plan = platform_plan(result, "Darwin")
                self.assertEqual(plan["cask"], [cask])
                self.assertEqual(plan["brew"], [])
                self.assertEqual(set(plan["preferences"]), paths)
                self.assertFalse(plan["tasks"])
                with self.assertRaises(AnsibleFilterError):
                    platform_plan(result, "Linux")
        self.assertTrue(selection(groups, layers, ["ghostty"], None, "ghostty")["skip"])
        with self.assertRaises(AnsibleFilterError):
            selection(groups, layers, [], None, "unknown")

    def test_legacy_desktop_override_and_policy(self):
        groups = ["controllers", "scope_test"]
        layers = dict(base=["common", "network_check"], profile=["ghostty"])
        selected = selection(
            groups, layers, [], None, desktop_casks=["kitty", "visual-studio-code"]
        )
        self.assertEqual(
            selected["roles"], ["common", "network_check", "kitty", "vscode"]
        )
        with self.assertRaises(AnsibleFilterError):
            selection(
                groups,
                layers,
                [],
                ["common", "network_check", "desktop"],
                desktop_casks=None,
                tool="invalid",
            )
        with self.assertRaises(AnsibleFilterError):
            selection(
                groups, layers, [], ["common", "network_check", "kitty"], tool="ghostty"
            )

    def test_independent_shell_tools(self):
        for tool, target in [
            ("tmux", ".tmux.conf"),
            ("zsh", ".zshrc"),
            ("starship", ".config/starship.toml"),
        ]:
            plan = platform_plan(self.resolve(extras=[tool]), "Darwin")
            self.assertEqual(set(plan["preferences"]), {target})
            self.assertIn(tool, plan["brew"])
            self.assertTrue(set(plan["brew"]).isdisjoint(set(SHELL) - {tool}))


class PolicyExample(unittest.TestCase):
    def test_scoped_network_and_ssh(self):
        policy = json.loads((ROOT / "examples/tailscale-policy.json").read_text())
        for grant in policy["grants"]:
            self.assertEqual(grant["src"], ["lab-controller"])
            self.assertEqual(grant["dst"], ["tag:lab"])
            self.assertEqual(set(grant["ip"]), {"tcp:22", "udp:60000-60009"})
        for rule in policy["ssh"]:
            self.assertEqual(set(rule["users"]), {"worker", "provision"})
        for case in policy["sshTests"]:
            self.assertEqual(case["dst"], ["tag:lab"])
            self.assertIn("root", case["deny"])


class TempHome(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = Path(t.name).resolve()


class Wizard(TempHome):
    def run_cli(self, *args, ok=True, stdin=""):
        p = subprocess.run(
            [str(ROOT / "fleet"), *args],
            cwd=ROOT,
            env=dict(os.environ, FLEET_HOME=str(self.home)),
            text=True,
            input=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        self.assertEqual(p.returncode == 0, ok, p.stdout)
        return p.stdout

    def test_create_edit_bundle_and_pin(self):
        self.run_cli(
            "init",
            "--non-interactive",
            "--scope",
            "lab",
            "--profile",
            "worker",
            "test-01",
            "--with",
            "shell",
        )
        target = ["test-01", "--scope", "lab"]
        self.run_cli(
            "init", *target, "--profile", "worker", "--non-interactive", ok=False
        )
        self.assertIn('"tmux"', self.run_cli("plan", *target))
        self.run_cli("apply", *target, ok=False)
        self.run_cli("pin", *target, "--node-id", "abc")
        self.run_cli("pin", *target, "--node-id", "xyz", ok=False)
        self.run_cli("init", *target, "--edit", "--non-interactive", "--with", "devbox")
        self.run_cli("bundle", *target, "--local")
        with tarfile.open(self.home / "previews/lab/test-01.tar.gz") as package:
            self.assertEqual(
                set(package.getnames()),
                {
                    "identity",
                    "join.sh",
                    "linux.sh",
                    "macos.sh",
                    "cloud-init.example.yml",
                },
            )
            self.assertEqual(
                package.extractfile("identity").read(), b"test-01\ntag:lab\n"
            )
        self.assertIn(
            "devbox", self.run_cli("plan", "--scope", "lab", "--group", "workers")
        )
        self.run_cli("plan", "--scope", "other", "test-01", ok=False)

    def test_remote_macbooks_and_tool_filter(self):
        for host in ("mac-01", "mac-02"):
            self.run_cli(
                "init",
                host,
                "--scope",
                "personal",
                "--profile",
                "workstation",
                "--group",
                "macbooks",
                "--user",
                "macuser",
                "--with",
                "kitty",
                "--non-interactive",
            )
        args = ["--scope", "personal", "--group", "macbooks", "--tool", "ghostty"]
        out = self.run_cli("plan", *args)
        self.assertIn("mac-01", out)
        self.assertIn("mac-02", out)
        self.assertIn('"ghostty"', out)
        self.assertNotIn('"kitty"', out)
        self.assertNotIn('"tmux"', out)
        self.assertIn("Pin verified", self.run_cli("sync", *args, ok=False))
        self.run_cli("pin", "mac-01", "--scope", "personal", "--node-id", "test123")
        self.run_cli(
            "init",
            "mac-03",
            "--scope",
            "personal",
            "--profile",
            "workstation",
            "--user",
            "root",
            "--non-interactive",
            ok=False,
        )
        self.run_cli("plan", "--scope", "personal", "--group", "macbooks:all", ok=False)
        self.assertNotIn("ghostty", self.run_cli("tools", "--profile", "worker"))
        self.assertIn("ghostty", self.run_cli("tools", "--profile", "controller"))

    def test_portable_installer_includes_all_profiles_and_declared_modules(self):
        self.run_cli("installer", "--local")
        artifact = self.home / "previews/fleet.sh"
        self.assertEqual(list(artifact.parent.iterdir()), [artifact])
        script = artifact.read_bytes()
        self.run_cli("installer", "--local")
        self.assertEqual(artifact.read_bytes(), script)
        payload = script.split(b"<<'__FLEET_ARCHIVE__'", 1)[1].split(b"\n", 1)[1]
        payload = payload.split(b"\n__FLEET_ARCHIVE__\n", 1)[0]
        with tarfile.open(
            fileobj=io.BytesIO(base64.b64decode(payload)), mode="r:gz"
        ) as archive:
            files = set(archive.getnames())
            for profile in fleet.LOCAL_PROFILES:
                self.assertIn(f"playbooks/group_vars/{profile}s.yml", files)
            for name, spec in NATIVE.items():
                self.assertIn(f"roles/{name}/module.yml", files)
                if spec.get("tasks"):
                    self.assertIn(f"roles/{name}/tasks/main.yml", files)
                if "desktop_preferences" in spec:
                    self.assertIn(f"roles/{name}/desktop.yml", files)
                for key in ("preferences", "desktop_preferences"):
                    for src in spec.get(key, {}).values():
                        self.assertIn(f"roles/{name}/files/{src}", files)
            self.assertTrue(
                {
                    "fleet",
                    "ansible.cfg",
                    "scripts/fleet.py",
                    "bootstrap/runtime.sh",
                    "roles/codex/tasks/main.yml",
                    "playbooks/plan.yml",
                }
                <= files
            )
            for entry in archive:
                self.assertTrue(entry.isfile())
                self.assertFalse(
                    entry.name.startswith(
                        (
                            "config/",
                            "inventories/",
                            ".git",
                            "ssh/",
                            "roles/desktop/",
                            "/",
                        )
                    )
                )
                self.assertNotIn("..", Path(entry.name).parts)
                if entry.name == "catalog.yml":
                    book = yaml.safe_load(archive.extractfile(entry).read())
                    self.assertEqual(
                        book, yaml.safe_load((ROOT / "catalog.yml").read_text())
                    )
                else:
                    self.assertEqual(
                        archive.extractfile(entry).read(),
                        (ROOT / entry.name).read_bytes(),
                    )

    def test_installer_stream_needs_complete_payload_and_tty_for_prompts(self):
        self.run_cli("installer", "--local")
        artifact = self.home / "previews/fleet.sh"
        script = artifact.read_bytes()

        def pipe(content, *flags):
            return subprocess.run(
                ["/bin/bash", "-s", "--", *flags],
                input=content,
                capture_output=True,
                start_new_session=True,
                timeout=10,
            )

        help_result = pipe(script, "--help")
        self.assertEqual(help_result.returncode, 0)
        self.assertIn(b"--non-interactive", help_result.stdout)
        no_tty = pipe(script)
        self.assertNotEqual(no_tty.returncode, 0)
        self.assertIn(b"ssh -t", no_tty.stderr)
        for n in (len(script) // 2, len(script) - 2):
            with self.subTest(length=n):
                interrupted = pipe(script[:n], "--help")
                self.assertNotEqual(interrupted.returncode, 0)
                self.assertEqual(interrupted.stdout, b"")

    def test_local_defaults_to_worker_and_is_independent_of_ssh_inventory(self):
        target = ["test-01", "--scope", "lab", "--non-interactive"]
        self.run_cli("init", *target, "--profile", "worker")
        folder = self.home / "inventories"
        before = {p: p.read_bytes() for p in folder.rglob("*.yml")}
        out = self.run_cli("local", *target, "--plan", "--with", "shell")
        self.assertIn("keep current network", out)
        self.assertIn('"tmux"', out)
        self.run_cli("local", *target, "--plan", "--with", "desktop", ok=False)
        self.run_cli("apply", "test-01", "--scope", "lab", ok=False)
        self.assertFalse((self.home / "local/worker.yml").exists())
        self.assertEqual({p: p.read_bytes() for p in folder.rglob("*.yml")}, before)

    def test_local_reuses_identity_and_refuses_implicit_retargeting(self):
        (self.home / "local").mkdir()
        (self.home / "local/worker.yml").write_text(
            "host: vm-01\nscope: team_a\nextra_roles: [shell]\nnode_id: test123\n"
        )
        out = self.run_cli("local", "--plan", "--non-interactive")
        self.assertIn("Tailscale tag:team-a", out)
        self.assertIn('"tmux"', out)
        self.run_cli("local", "other", "--non-interactive", "--plan", ok=False)
        self.run_cli(
            "local", "--scope", "other", "--plan", "--non-interactive", ok=False
        )

    def test_pinned_node_checked_before_bootstrap(self):
        state = self.home / "local/worker.yml"
        state.parent.mkdir()
        state.write_text("host: vm-01\nscope: team_a\nnode_id: pinned\n")
        args = SimpleNamespace(
            host=None,
            scope=None,
            enable=None,
            disable=None,
            non_interactive=True,
            plan=False,
            tailscale=False,
        )
        with (
            patch.object(fleet, "HOME", self.home),
            patch.object(fleet, "play"),
            patch.object(fleet, "bootstrap_local") as bootstrap,
            patch.object(fleet, "local_node_id", return_value="other"),
        ):
            with self.assertRaisesRegex(ValueError, "node ID changed"):
                fleet.local_action(args, revision=None)
            bootstrap.assert_not_called()

    def test_local_connection_rejected_in_remote_mode(self):
        self.run_cli(
            "init",
            "test-01",
            "--scope",
            "lab",
            "--profile",
            "worker",
            "--non-interactive",
        )
        path = self.home / "inventories/lab/host_vars/test-01.yml"
        path.write_text(
            "ansible_connection: local\nansible_host: 127.0.0.1\nfleet_local_worker: true\n"
        )
        self.run_cli("plan", "test-01", "--scope", "lab", ok=False)

    def test_cancel_and_controller(self):
        self.run_cli("init", "--remote", stdin="personal\nbook\ncontroller\n\n\nn\n")
        self.assertFalse((self.home / "inventories").exists())
        self.run_cli("init", "--remote", stdin="personal\nbook\ncontroller\n\n\ny\n")
        self.assertIn("book controller", self.run_cli("list", "--scope", "personal"))

    def test_reject_invalid_writes(self):
        for host in ["../path", "all", "group:other", "-evil"]:
            self.run_cli(
                "init",
                host,
                "--scope",
                "lab",
                "--profile",
                "worker",
                "--non-interactive",
                ok=False,
            )
        self.run_cli(
            "init",
            "test-01",
            "--scope",
            "lab",
            "--profile",
            "worker",
            "--without",
            "codex",
            "--non-interactive",
            ok=False,
        )
        self.assertFalse((self.home / "inventories").exists())
        (self.home / "inventories").symlink_to(ROOT)
        self.run_cli(
            "init",
            "test-01",
            "--scope",
            "lab",
            "--profile",
            "worker",
            "--non-interactive",
            ok=False,
        )


class Migration(TempHome):
    def setUp(self):
        super().setUp()
        self.repo = self.home / "repo"
        self.src = self.repo / "config/.config"
        self.src.mkdir(parents=True)
        (self.src / "state").write_text("private")
        self.link = self.home / ".config"
        self.link.symlink_to("repo/config/.config")

    def test_restore_keeps_new_data(self):
        detach(self.home, self.repo)
        self.assertFalse(self.link.is_symlink())
        (self.link / "state").write_text("new state")
        restore(self.home, self.repo)
        self.assertEqual((self.link / "state").read_text(), "private")
        self.assertEqual(
            (self.home / ".fleet-stow-backup/detached/.config/state").read_text(),
            "new state",
        )

    def test_refuse_unrelated_link(self):
        (self.home / ".zshrc").symlink_to(self.src / "state")
        with self.assertRaises(ValueError):
            inspect(self.home, self.repo)

    def test_refuse_rollback_to_changed_source(self):
        detach(self.home, self.repo)
        (self.src / "state").write_text("changed")
        with self.assertRaises(ValueError):
            restore(self.home, self.repo)
        self.assertFalse(self.link.is_symlink())

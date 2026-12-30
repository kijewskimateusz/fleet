from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

from scripts import fleet, installation
from tests.fixture import ROOT, environment


class Machine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "state"
        self.home.mkdir(mode=0o700)
        self.state = self.home / "local/machine.yml"

    def cli(self, *args, ok=True):
        result = subprocess.run(
            [ROOT / "fleet", *args],
            cwd=self.base,
            env=environment(self.base),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode == 0, ok, result.stdout)
        return result.stdout

    def test_local_setup_is_inventory_independent(self):
        args = (
            "init",
            "--non-interactive",
            "--name",
            "personal-01",
            "--scope",
            "lab",
            "--profile",
            "minimal",
            "--with",
            "tmux",
        )
        self.cli(*args, "--plan")
        self.assertFalse(self.state.exists())
        self.cli(*args, "--no-apply")
        self.assertFalse((self.home / "inventories").exists())
        saved = self.state.read_bytes()
        self.assertIn("tmux", self.cli("plan"))
        self.assertIn("profile: minimal", self.cli("profile"))
        self.cli("install", "unknown-tool", ok=False)
        self.cli("sync", "--installed", ok=False)
        self.assertEqual(self.state.read_bytes(), saved)

    def test_failed_or_simulated_install_does_not_change_choices(self):
        args = ("install", "fzf", "bat")
        with (
            patch.object(fleet, "HOME", self.home),
            patch.object(fleet, "INSTALLED", False),
        ):
            fleet.write(
                self.state,
                dict(
                    host="test",
                    scope="lab",
                    profile="minimal",
                    extra_roles=["tmux"],
                    disabled_roles=["bat"],
                    prepared=True,
                ),
            )
            before = self.state.read_bytes()
            with patch.object(fleet, "play") as play:
                with patch("sys.argv", ["fleet", *args, "--check"]):
                    fleet.run(fleet.parse_args())
                self.assertEqual(self.state.read_bytes(), before)
                self.assertEqual(
                    [call.kwargs["tool"] for call in play.call_args_list[-2:]],
                    ["fzf", "bat"],
                )
                play.side_effect = [
                    None,
                    None,
                    subprocess.CalledProcessError(1, "ansible-playbook"),
                ]
                with (
                    patch("sys.argv", ["fleet", *args]),
                    self.assertRaises(subprocess.CalledProcessError),
                ):
                    fleet.run(fleet.parse_args())
                self.assertEqual(self.state.read_bytes(), before)
                play.side_effect = None
                with patch("sys.argv", ["fleet", *args]):
                    fleet.run(fleet.parse_args())
            settings = yaml.safe_load(self.state.read_text())
            self.assertEqual(settings["extra_roles"], ["tmux", "fzf", "bat"])
            self.assertEqual(settings["disabled_roles"], [])

    def test_failed_upgrade_leaves_previous_launcher_and_profile(self):
        bundle = self.base / "bundle"
        bundle.mkdir()
        (bundle / "fleet").write_text("new")
        bin_dir = self.base / "bin"
        bin_dir.mkdir()
        launcher = bin_dir / "fleet"
        previous = f"#!/bin/bash\n{installation.MARKER}\nexit 0\n"
        launcher.write_text(previous)
        fleet.write(self.state, {"profile": "minimal"})
        with patch.object(
            subprocess, "run", side_effect=subprocess.CalledProcessError(1, "uv")
        ):
            with self.assertRaises(subprocess.CalledProcessError):
                installation.install(bundle, self.home, bin_dir)
        self.assertEqual(launcher.read_text(), previous)
        self.assertFalse(list((self.home / "releases").iterdir()))
        self.assertEqual(fleet.read(self.state), {"profile": "minimal"})
        launcher.write_text("a different program")
        with self.assertRaisesRegex(ValueError, "Refusing to overwrite"):
            installation.install(bundle, self.home, bin_dir)
        self.assertEqual(launcher.read_text(), "a different program")

    def test_explicit_install_promotes_only_the_selected_config_only_tool(self):
        with (
            patch.object(fleet, "HOME", self.home),
            patch.object(fleet.platform, "system", return_value="Darwin"),
            patch.object(fleet, "play"),
        ):
            with patch(
                "sys.argv",
                [
                    "fleet",
                    "init",
                    "--profile",
                    "controller",
                    "--config-only",
                    "tmux,kitty",
                    "--non-interactive",
                    "--no-apply",
                ],
            ):
                fleet.run(fleet.parse_args())
            before = self.state.read_bytes()
            self.assertEqual(
                fleet.read(self.state)["config_only_roles"], ["tmux", "kitty"]
            )
            with patch("sys.argv", ["fleet", "install", "tmux", "--check"]):
                fleet.run(fleet.parse_args())
            self.assertEqual(self.state.read_bytes(), before)
            with patch("sys.argv", ["fleet", "install", "tmux"]):
                fleet.run(fleet.parse_args())
            self.assertEqual(fleet.read(self.state)["config_only_roles"], ["kitty"])
            self.assertIn("tmux", fleet.read(self.state)["extra_roles"])

    def test_source_disallows_inline_tokens_and_helpers(self):
        for value in [
            "https://user:token@example.invalid/repo",
            "https://example.invalid/repo?secret=token",
            "ext::helper",
            "-oProxyCommand",
        ]:
            with self.assertRaises(ValueError):
                fleet.validate_origin(value)
        for value in [
            "git@example.invalid:repo.git",
            "https://example.invalid/repo",
            "/tmp/local.git",
        ]:
            self.assertEqual(fleet.validate_origin(value), value)

    def test_standalone_profile_listing_and_no_auto_install_in_preview(self):
        self.cli("installer", "--local")
        self.assertTrue((self.home / "previews/fleet.sh").is_file())
        self.assertFalse((self.home / "bin/fleet").exists())
        self.assertFalse(self.state.exists())
        profiles = self.cli("profiles")
        for key in fleet.LOCAL_PROFILES:
            self.assertIn(key, profiles)

    def test_setup_wizard_offers_profiles_supported_by_the_host(self):
        for system, profiles, default in [
            ("Linux", ("worker", "minimal"), "worker"),
            ("Darwin", fleet.LOCAL_PROFILES, "workstation"),
        ]:
            with (
                self.subTest(system=system),
                patch.object(fleet, "HOME", self.home),
                patch.object(fleet.platform, "system", return_value=system),
                patch.object(fleet, "play"),
                patch.object(fleet, "customize") as customize,
                patch("builtins.input", return_value="") as prompt,
                patch(
                    "sys.argv",
                    ["fleet", "init", "--name", "test", "--scope", "lab", "--plan"],
                ),
            ):
                fleet.run(fleet.parse_args())
                prompt.assert_called_once_with(
                    f"Profile [{'/'.join(profiles)}] ({default}): "
                )
                self.assertEqual(customize.call_args.args[1], default)
                self.assertFalse(self.state.exists())

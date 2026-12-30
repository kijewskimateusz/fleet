import base64
import io
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import yaml
from ansible.errors import AnsibleFilterError

from plugins.filter.selection import platform_plan, selection, validate_catalog
from scripts import fleet
from tests.fixture import environment, git, setup_remote

OFFICE = {
    "apps": {"zoom": {"cask": "zoom"}},
    "bundles": {"office": ["teams", "slack", "zoom", "chrome"]},
}


class BundleSelection(unittest.TestCase):
    def test_expansion_exclusions_filter_and_policy(self):
        layers = {
            "base": ["common", "network_check"],
            "profile": ["tmux", "office"],
            "host": ["teams"],
        }
        plan = selection(
            ["workstations", "scope_lab"],
            layers,
            ["zoom"],
            None,
            tool="office",
            working_catalog=OFFICE,
        )
        actual = platform_plan(plan, "Darwin")
        self.assertEqual(
            set(actual["cask"]), {"slack", "google-chrome", "microsoft-teams"}
        )
        self.assertEqual(len(actual["cask"]), 3)
        self.assertEqual(actual["preferences"], {})
        self.assertEqual(plan["sources"]["teams"], ["profile", "host"])
        with self.assertRaises(AnsibleFilterError):
            selection(
                ["workstations", "scope_lab"],
                layers,
                [],
                ["common", "network_check", "tmux", "teams"],
                working_catalog=OFFICE,
            )
        with self.assertRaises(AnsibleFilterError):
            platform_plan(plan, "Linux")
        with self.assertRaises(AnsibleFilterError):
            selection(
                ["workers", "scope_lab"],
                dict(layers, scope=["git", "codex", "t3code"]),
                [],
                None,
                working_catalog=OFFICE,
            )

    def test_sanitized_recipes_only(self):
        for data in [
            {"apps": {"bad": {"cask": "--force"}}},
            {"apps": {"bad": {"brew": "foo; run"}}},
            {"apps": {"bad": {"brew": "abc", "tasks": True}}},
            {"apps": {"bad": {"cask": "foo", "brew": "foo"}}},
            {"bundles": {"bad": ["missing"]}},
            {"bundles": {"bad": ["teams", "teams"]}},
            {"bundles": {"one": ["teams"], "two": ["one"]}},
            {"bundles": {"shell": ["git"]}},
            {"bundles": {"git": ["tmux"]}},
            {"bundles": {"../path": ["tmux"]}},
        ]:
            with self.subTest(data=data), self.assertRaises(AnsibleFilterError):
                validate_catalog(data)


class CatalogCommands(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.src = setup_remote(self.work)
        self.catalog = self.src / "catalog.yml"
        self.catalog.write_text("apps: {}\nbundles: {}\n")
        self.home = self.work / "state"
        self.binary = self.src / "fleet"

    def installed(self, published=False):
        # A separate release with its own immutable catalog and the test venv.
        root = self.work / "release"
        shutil.copytree(
            self.src, root, symlinks=True, ignore=shutil.ignore_patterns(".git")
        )
        (root / ".installed").touch()
        if published:
            (root / "FLEET_REVISION").write_text(git(self.work, "rev-parse", "HEAD"))
        self.binary = root / "fleet"
        return root

    def cli(self, *args, ok=True):
        result = subprocess.run(
            [self.binary, *args],
            cwd=self.work,
            env=environment(self.work),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode == 0, ok, result.stdout)
        return result.stdout

    def test_catalog_crud(self):
        self.cli("apps", "add", "zoom", "--cask")
        self.cli("apps", "add", "rg", "--brew", "ripgrep")
        self.assertIn("ripgrep", self.cli("apps"))
        self.cli("bundles", "create", "office", "teams", "slack")
        self.cli("bundles", "add", "office", "zoom", "chrome")
        self.assertIn(
            "office teams slack zoom chrome", self.cli("bundles", "show", "office")
        )
        before = self.catalog.read_bytes()
        for command in [
            ("apps", "remove", "zoom"),
            ("bundles", "add", "office", "chrome"),
            ("bundles", "remove", "office", "rg"),
            ("bundles", "delete", "missing"),
            ("apps", "add", "office", "--cask"),
            ("apps", "add", "dup", "--cask", "slack"),
            ("bundles", "create", "bad", "bogus"),
        ]:
            self.cli(*command, ok=False)
            self.assertEqual(before, self.catalog.read_bytes())
        self.cli("bundles", "remove", "office", "zoom", "chrome")
        self.cli("apps", "remove", "zoom")
        self.cli("bundles", "delete", "office")
        self.assertEqual(
            yaml.safe_load(self.catalog.read_bytes()),
            {"apps": {"rg": {"brew": "ripgrep"}}, "bundles": {}},
        )
        self.assertFalse((self.work / "state/local/machine.yml").exists())

    def test_profile_reference_and_filter(self):
        self.catalog.write_text(yaml.safe_dump(OFFICE))
        target = ["mac-01", "--scope", "lab"]
        self.cli(
            "init",
            *target,
            "--profile",
            "controller",
            "--with",
            "office",
            "--non-interactive"
        )
        plan = self.cli("plan", *target, "--tool", "office")
        self.assertIn('"zoom"', plan)
        self.assertNotIn('"ghostty"', plan)
        self.assertIn("is used by", self.cli("bundles", "delete", "office", ok=False))

    def test_local_install_keeps_a_named_reference(self):
        home = self.work / "state"
        with patch.object(fleet, "HOME", home), patch.object(
            fleet, "INSTALLED", True
        ), patch.object(fleet, "play") as play:
            self.catalog.write_text(yaml.safe_dump(OFFICE))
            fleet.link_repository(self.src)
            state = home / "local/machine.yml"
            fleet.write(
                state,
                dict(
                    profile="workstation", host="mac", scope="personal", prepared=True
                ),
            )
            with patch("sys.argv", ["fleet", "install", "office"]), patch.object(
                fleet.platform, "system", return_value="Darwin"
            ):
                fleet.run(fleet.parse_args())
            self.assertEqual(fleet.read(state)["extra_roles"], ["office"])
            self.assertEqual(play.call_args.kwargs["tool"], "office")
            self.assertEqual(play.call_args.kwargs["working_catalog"], OFFICE)
            self.assertEqual(play.call_count, 2)

    def test_self_install_links_the_checkout_without_a_private_catalog(self):
        with patch.object(fleet, "ROOT", self.src), patch.object(
            fleet, "HOME", self.home
        ), patch.object(fleet, "subprocess") as runner:
            with fleet.lock(), patch("sys.argv", ["fleet", "self-install", "--local"]):
                fleet.run(fleet.parse_args())
            runner.run.assert_called_once()
        release = self.installed()
        original = (release / "catalog.yml").read_bytes()
        self.assertEqual(self.cli("repo").strip(), str(self.src))
        self.cli("apps", "add", "rg", "--brew", "ripgrep")
        self.cli("bundles", "create", "work", "rg", "fzf")
        self.assertIn("ripgrep", self.cli("apps"))
        self.assertIn("rg", self.cli("tools"))
        self.assertIn("work rg fzf", self.cli("bundles", "show", "work"))
        self.assertEqual(
            yaml.safe_load(self.catalog.read_bytes()),
            {"apps": {"rg": {"brew": "ripgrep"}}, "bundles": {"work": ["rg", "fzf"]}},
        )
        self.assertEqual(git(self.work, "diff", "--cached", "--name-only"), "")
        self.assertEqual(git(self.work, "diff", "--name-only"), "catalog.yml")
        self.assertFalse((self.home / "local/catalog.yml").exists())
        self.assertEqual((release / "catalog.yml").read_bytes(), original)
        self.cli("bundles", "delete", "work")
        self.cli("apps", "remove", "rg")

    def test_portable_catalog_is_read_only_until_a_checkout_is_linked(self):
        self.catalog.write_text(yaml.safe_dump(OFFICE))
        self.installed()
        self.assertIn("read-only", self.cli("bundles", "show", "office"))
        self.assertIn("fleet repo", self.cli("apps", "add", "rg", "--brew", ok=False))
        self.cli("repo", "release", ok=False)
        self.cli("repo", "src")
        self.cli("bundles", "remove", "office", "zoom")
        self.cli("apps", "remove", "zoom")
        self.assertNotIn("zoom", self.cli("tools"))
        self.assertNotIn("zoom", self.cli("bundles", "show", "office"))
        self.cli("repo", "--detach")
        self.assertIn("zoom", self.cli("bundles", "show", "office"))
        self.cli("bundles", "delete", "office", ok=False)
        self.assertFalse((self.home / "local/catalog.yml").exists())
        self.assertNotIn("zoom", self.catalog.read_text())

    def test_broken_checkout_and_link_never_redirect_writes(self):
        self.installed()
        self.cli("repo", "src")
        target = self.work / "outside.yml"
        self.catalog.rename(target)
        self.catalog.symlink_to(target)
        self.cli("apps", "add", "rg", "--brew", ok=False)
        self.assertEqual(target.read_text(), "apps: {}\nbundles: {}\n")
        self.src.rename(self.work / "moved")
        self.assertIn("unavailable", self.cli("bundles"))
        self.cli("bundles", "create", "work", "tmux", ok=False)
        self.assertFalse(self.src.exists())
        self.assertFalse((self.home / "local/catalog.yml").exists())

    def test_existing_private_data_is_preserved_and_never_implicitly_shared(self):
        self.installed()
        self.cli("repo", self.src)
        private = self.home / "local/catalog.yml"
        private.write_text(yaml.safe_dump(OFFICE))
        before = private.read_bytes()
        self.assertIn("Legacy catalog", self.cli("bundles"))
        self.cli("bundles", "create", "work", "fzf")
        self.assertNotIn("zoom", self.cli("tools"))
        self.assertNotIn("office", self.catalog.read_text())
        self.assertEqual(private.read_bytes(), before)

    def test_installed_sync_ignores_drafts_and_local_commits(self):
        self.cli("bundles", "create", "work", "tmux")
        (self.src / "playbooks/site.yml").write_text(
            "---\n- ansible.builtin.import_playbook: plan.yml\n"
        )
        git(self.work, "commit", "-am", "Publish a plan-only lab")
        git(self.work, "push", "origin", "master")
        self.installed(published=True)
        self.cli("repo", self.src)
        self.cli("source", self.work / "origin.git")
        self.cli(
            "init",
            "--profile",
            "minimal",
            "--with",
            "work",
            "--non-interactive",
            "--no-apply",
        )
        self.cli("bundles", "add", "work", "fzf")
        self.assertIn('"fzf"', self.cli("plan", "--tool", "work"))
        self.assertNotIn('"fzf"', self.cli("sync", "--tool", "work"))
        git(self.work, "commit", "-am", "Local edit")
        self.assertNotIn('"fzf"', self.cli("sync", "--tool", "work"))
        git(self.work, "push", "origin", "master")
        self.assertIn('"fzf"', self.cli("sync", "--tool", "work"))
        self.assertNotIn('"fzf"', self.cli("sync", "--installed", "--tool", "work"))

    def test_release_contains_only_pushed_and_compatible_definitions(self):
        self.catalog.write_text(
            yaml.safe_dump(
                {
                    **OFFICE,
                    "bundles": {**OFFICE["bundles"], "terminal": ["tmux", "fzf"]},
                }
            )
        )
        git(self.work, "add", "catalog.yml")
        git(self.work, "commit", "-m", "Declare two bundles")
        git(self.work, "push", "origin", "master")
        self.cli("bundles", "add", "office", "notion")
        for full in [True, False]:
            self.cli("installer", *(["--full"] if full else []))
            artifact = (
                self.work
                / "state/bundles"
                / ("fleet.sh" if full else "fleet-worker.sh")
            )
            payload = (
                artifact.read_bytes()
                .split(b"<<'__FLEET_ARCHIVE__'", 1)[1]
                .split(b"\n", 1)[1]
            )
            with tarfile.open(
                fileobj=io.BytesIO(
                    base64.b64decode(payload.split(b"\n__FLEET_ARCHIVE__")[0])
                )
            ) as tar:
                book = yaml.safe_load(tar.extractfile("catalog.yml").read())
            self.assertEqual(book["bundles"]["terminal"], ["tmux", "fzf"])
            self.assertEqual(book["apps"], OFFICE["apps"] if full else {})
            self.assertEqual(
                book["bundles"].get("office"),
                OFFICE["bundles"]["office"] if full else None,
            )

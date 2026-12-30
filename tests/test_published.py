import base64
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from playbooks.library.fleet_preferences import STATE, reconcile
from scripts import fleet
from scripts.published import PUBLIC_ORIGIN, snapshot
from tests.fixture import environment, git, setup_remote


class Published(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.src = setup_remote(self.work)
        self.file = self.src / "roles/tmux/files/tmux.conf"
        self.base = git(self.work, "rev-parse", "HEAD")

    def cli(self, *args, success=True):
        result = subprocess.run(
            [self.src / "fleet", *args],
            cwd=self.src,
            env=environment(self.work),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=60,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout)
        return result.stdout

    def artifact(self, folder="bundles"):
        script = (self.work / "state" / folder / "fleet.sh").read_bytes()
        payload = script.split(b"<<'__FLEET_ARCHIVE__'", 1)[1].split(b"\n", 1)[1]
        with tarfile.open(
            fileobj=io.BytesIO(
                base64.b64decode(payload.split(b"\n__FLEET_ARCHIVE__")[0])
            )
        ) as tar:
            return {f.name: tar.extractfile(f).read() for f in tar}

    def test_legacy_worker_upgrade_gets_the_same_installer(self):
        # A previous worker CLI invokes the fetched builder with full=False.
        with patch.object(fleet, "ROOT", self.src), patch.object(
            fleet, "HOME", self.work / "state"
        ), fleet.lock():
            artifact = fleet.installer(self.base, full=False)
        legacy = artifact.read_bytes()
        self.assertIn("playbooks/group_vars/controllers.yml", self.artifact())
        self.cli("installer")
        self.assertEqual(legacy, (self.work / "state/bundles/fleet.sh").read_bytes())

    def test_only_a_push_to_master_changes_the_release(self):
        original = self.file.read_bytes()
        self.file.write_text("staged")
        git(self.work, "add", str(self.file))
        self.file.write_text("unstaged")
        self.cli("installer", "--local")
        self.assertEqual(
            self.artifact("previews")["roles/tmux/files/tmux.conf"], b"unstaged"
        )
        self.cli("installer")
        self.assertEqual(self.artifact()["roles/tmux/files/tmux.conf"], original)
        git(self.work, "commit", "-m", "Keep on laptop")
        git(self.work, "push", "origin", "HEAD:refs/heads/topic")
        # A stale or forged local tracking ref must never affect the selection.
        git(self.work, "update-ref", "refs/remotes/origin/master", "HEAD")
        before = git(self.work, "status", "--porcelain")
        self.assertIn(self.base, self.cli("installer"))
        self.assertEqual(self.artifact()["roles/tmux/files/tmux.conf"], original)
        git(self.work, "push", "origin", "master")
        self.cli("installer")
        self.assertEqual(self.artifact()["roles/tmux/files/tmux.conf"], b"staged")
        self.assertEqual(
            self.artifact()["FLEET_REVISION"],
            git(self.work, "rev-parse", "HEAD").encode(),
        )
        self.assertEqual(before, git(self.work, "status", "--porcelain"))
        self.assertEqual(self.file.read_text(), "unstaged")

    def test_public_installer_only_embeds_the_official_https_source(self):
        self.cli("installer")
        self.assertNotIn("FLEET_SOURCE", self.artifact())
        # Exercise the public URL against a disposable on-disk remote.
        env = environment(self.work)
        env.update(
            FLEET_ORIGIN=PUBLIC_ORIGIN,
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0=f"url.{self.work / 'origin.git'}.insteadOf",
            GIT_CONFIG_VALUE_0=PUBLIC_ORIGIN,
        )
        (self.src / ".installed").touch()
        subprocess.run(
            [self.src / "fleet", "installer"], cwd=self.src, env=env, check=True
        )
        self.assertEqual(
            self.artifact()["FLEET_SOURCE"].decode().strip(), PUBLIC_ORIGIN
        )

    def test_pinned_source_and_failed_fetch(self):
        with snapshot(self.src) as (tree, sha):
            self.assertEqual(sha, self.base)
            self.file.write_text("second")
            git(self.work, "commit", "-am", "Next revision")
            git(self.work, "push", "origin", "master")
            self.assertNotEqual(
                (tree / "roles/tmux/files/tmux.conf").read_text(), "second"
            )
        self.assertFalse(tree.exists())
        (self.work / "origin.git").rename(self.work / "offline")
        self.assertIn("No local fallback", self.cli("installer", success=False))
        self.assertFalse((self.work / "state/bundles").exists())
        self.cli("installer", "--local")

    def test_publisher_dry_run_ignores_local_edits_and_never_pushes(self):
        self.cli("installer")
        artifact = self.work / "state/bundles/fleet.sh"
        digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
        self.file.write_text("pending")
        refs = git(self.work, "ls-remote", "origin")
        result = subprocess.check_output(
            ["/bin/bash", self.src / "scripts/publish-installer.sh", "--dry-run"],
            cwd=self.src,
            env=environment(self.work),
            text=True,
        )
        self.assertIn(digest, result)
        self.assertIn("Nothing published", result)
        self.assertEqual(refs, git(self.work, "ls-remote", "origin"))

    def test_missing_release_fails_closed(self):
        git(self.work, "rm", "playbooks/site.yml")
        git(self.work, "commit", "-m", "Incomplete")
        git(self.work, "push", "origin", "master")
        self.assertIn(
            "missing playbooks/site.yml", self.cli("installer", success=False)
        )

    def test_links_in_published_sources_fail_closed(self):
        self.file.unlink()
        self.file.symlink_to("/etc/hosts")
        git(self.work, "commit", "-am", "Unsafe link")
        git(self.work, "push", "origin", "master")
        self.assertIn("Unexpected link", self.cli("installer", success=False))

    def test_bundle_uses_pushed_source(self):
        target = ["test-01", "--scope", "lab"]
        self.cli("init", *target, "--profile", "worker", "--non-interactive")
        path = self.src / "bootstrap/linux.sh"
        original = path.read_bytes()
        path.write_text("local only")
        self.cli("bundle", *target)
        with tarfile.open(self.work / "state/bundles/lab/test-01.tar.gz") as tar:
            self.assertEqual(tar.extractfile("linux.sh").read(), original)

    def test_ghostty_only_installs_and_syncs_its_published_profile(self):
        # Isolate the user directory and skip the package manager on the test host.
        self.cli(
            "init",
            "book",
            "--profile",
            "controller",
            "--scope",
            "personal",
            "--with",
            "kitty,aerospace",
            "--group",
            "macbooks",
            "--non-interactive",
        )
        home = self.work / "state" / "test-home"
        home.mkdir()
        (self.src / "playbooks/site.yml").write_text("""---
- ansible.builtin.import_playbook: plan.yml
- hosts: all
  gather_facts: true
  vars:
    fleet_owner: "{{ ansible_facts.user_id }}"
    fleet_home: "{{ lookup('env', 'FLEET_HOME') }}/test-home"
  tasks:
    - ansible.builtin.set_fact:
        fleet_install: "{{ fleet | fleet_platform_plan('Darwin') }}"
    - ansible.builtin.assert:
        that:
          - fleet_install.cask == ['ghostty']
          - fleet_install.brew == [] and fleet_install.apt == [] and fleet_install.tasks == []
    - ansible.builtin.import_tasks: tasks/paths.yml
    - ansible.builtin.set_fact:
        fleet_install: "{{ fleet_install | combine({'cask': []}) }}"
    - ansible.builtin.import_tasks: tasks/install.yml
      when: not fleet_preferences_only | default(false)
    - ansible.builtin.import_tasks: tasks/preferences.yml
""")
        git(self.work, "commit", "-am", "Isolated desktop test")
        git(self.work, "push", "origin", "master")
        target = ["--scope", "personal", "--group", "macbooks", "--tool", "ghostty"]
        src = self.src / "roles/ghostty/files/config"
        dst = home / ".config/ghostty/config"
        self.cli("apply", *target)
        self.assertEqual(dst.read_bytes(), src.read_bytes())
        self.assertFalse((home / ".config/kitty").exists())
        self.assertFalse((home / ".aerospace.toml").exists())
        self.assertFalse((home / ".tmux.conf").exists())
        src.write_text("font-size = 15\n")
        git(self.work, "commit", "-am", "Change only Ghostty")
        git(self.work, "push", "origin", "master")
        src.write_text("font-size = 19\n")
        self.cli("sync", *target)
        self.assertEqual(dst.read_text(), "font-size = 15\n")
        dst.write_text("font-size = 17\n")
        self.assertIn("Local files protected", self.cli("sync", *target, success=False))
        self.assertEqual(dst.read_text(), "font-size = 17\n")

    def test_same_revision_across_scopes_and_actions(self):
        # A fake trusted playbook prints its source directory and controller variables.
        for scope in ("lab", "office"):
            self.cli(
                "init",
                "test-01",
                "--scope",
                scope,
                "--profile",
                "controller",
                "--non-interactive",
            )
        (self.src / "playbooks/site.yml").write_text("""---
- name: Inspect revision
  hosts: all
  gather_facts: false
  tasks:
    - name: Show inputs
      ansible.builtin.debug:
        msg: "published {{ fleet_requested_scope }} {{ fleet_revision }} {{ ansible_check_mode }}"
""")
        git(self.work, "commit", "-am", "Instrument test play")
        revision = git(self.work, "rev-parse", "HEAD")
        git(self.work, "push", "origin", "master")
        (self.src / "playbooks/site.yml").write_text("invalid YAML [")
        (self.src / "ansible.cfg").write_text("invalid INI")
        for action in ("sync", "status"):
            output = (
                self.cli("sync", "--all")
                if action == "sync"
                else self.cli("status", "--all")
            )
            self.assertEqual(output.count("Source: origin/master"), 1)
            for scope in ("lab", "office"):
                self.assertIn(
                    f"published {scope} {revision} {action=='status'}", output
                )
        for action in ("apply", "doctor", "update"):
            output = self.cli(action, "test-01", "--scope", "lab", "--check")
            self.assertIn(f"published lab {revision} True", output)


class Preferences(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.files = {".zshrc": "original\n", ".tmux.conf": "shared\n"}
        for path, content in self.files.items():
            (self.home / path).write_text(content)
        reconcile(self.home, "a" * 40, self.files, "seed", False)
        self.state = self.home / STATE
        self.target = self.home / ".tmux.conf"
        self.files[".tmux.conf"] = "changed\n"

    def run_sync(self, action="sync", check=False):
        return reconcile(self.home, "b" * 40, self.files, action, check)

    def test_local_adoption_is_strict_and_keeps_the_first_published_sync_safe(self):
        self.state.unlink()

        def adopt(check=False):
            return reconcile(self.home, None, self.files, "adopt", check)

        self.assertTrue(adopt()["failed"])
        self.assertFalse(self.state.exists())
        self.assertEqual(self.target.read_text(), "shared\n")
        self.files[".tmux.conf"] = self.target.read_text()
        self.assertTrue(adopt(True)["changed"])
        self.assertFalse(self.state.exists())
        self.assertTrue(adopt()["changed"])
        self.assertFalse(adopt()["changed"])
        self.assertIsNone(json.loads(self.state.read_text())["revision"])
        with self.assertRaises(ValueError):
            reconcile(self.home, None, self.files, "sync", False)
        self.target.write_text("private change")
        self.assertEqual(
            reconcile(self.home, None, self.files, "status", True)["states"][
                ".tmux.conf"
            ],
            "local changes",
        )
        self.assertTrue(self.run_sync()["failed"])
        self.target.write_text("shared\n")
        self.files[".tmux.conf"] = "published"
        self.assertTrue(self.run_sync()["changed"])
        self.assertEqual(self.target.read_text(), "published")
        self.assertEqual(json.loads(self.state.read_text())["revision"], "b" * 40)

    def test_check_status_and_repeat(self):
        original = self.state.read_bytes()
        self.assertEqual(
            self.run_sync("status")["states"][".tmux.conf"], "update available"
        )
        self.assertTrue(self.run_sync(check=True)["changed"])
        self.assertEqual(self.target.read_text(), "shared\n")
        self.assertEqual(self.state.read_bytes(), original)
        self.assertTrue(self.run_sync()["changed"])
        self.assertEqual(self.target.read_text(), "changed\n")
        self.assertEqual(json.loads(self.state.read_bytes())["revision"], "b" * 40)
        self.assertFalse(self.run_sync()["changed"])

    def test_conflict_blocks_other_writes_and_state(self):
        old = self.state.read_bytes()
        (self.home / ".zshrc").write_text("local edit")
        self.assertEqual(self.run_sync("status")["states"][".zshrc"], "local changes")
        self.files[".zshrc"] = "new version"
        self.assertEqual(self.run_sync()["states"][".zshrc"], "conflict")
        self.assertEqual(self.target.read_text(), "shared\n")
        self.assertEqual(self.state.read_bytes(), old)

    def test_partial_sync_preserves_unrelated_checksums_and_revisions(self):
        baseline = json.loads(self.state.read_bytes())
        zsh = self.home / ".zshrc"
        zsh.write_text("local")
        requested = {".tmux.conf": "new tmux"}
        revision = "b" * 40
        preview = reconcile(self.home, revision, requested, "sync", True, partial=True)
        self.assertTrue(preview["changed"])
        self.assertEqual(json.loads(self.state.read_bytes()), baseline)
        result = reconcile(self.home, revision, requested, "sync", False, partial=True)
        self.assertTrue(result["changed"])
        self.assertEqual(result["states"], {".tmux.conf": "updated"})
        self.assertEqual(zsh.read_text(), "local")
        state = json.loads(self.state.read_bytes())
        self.assertEqual(state["files"][".zshrc"], baseline["files"][".zshrc"])
        self.assertEqual(state["revision"], baseline["revision"])
        self.assertEqual(state["revisions"], {".tmux.conf": revision})
        repeat = reconcile(self.home, revision, requested, "sync", False, partial=True)
        self.assertFalse(repeat["changed"])
        self.assertEqual(repeat["applied"], revision)
        self.assertEqual(self.run_sync("status")["applied"], "mixed")
        self.assertEqual(self.run_sync("status")["states"][".zshrc"], "local changes")
        self.assertFalse(
            reconcile(self.home, "c" * 40, {}, "sync", False, partial=True)["changed"]
        )
        self.assertEqual(json.loads(self.state.read_bytes()), state)

    def test_protect_unknown_changed_or_deleted_files(self):
        self.state.unlink()
        self.assertTrue(self.run_sync()["failed"])
        self.target.unlink()
        self.assertTrue(self.run_sync()["failed"])
        self.target.symlink_to(self.home / ".zshrc")
        with self.assertRaises(ValueError):
            self.run_sync()

    def test_protect_parent_links_and_secrets(self):
        self.files[".ssh/config"] = "unapproved"
        with self.assertRaises(ValueError):
            self.run_sync()
        del self.files[".ssh/config"]
        self.files[".config/starship.toml"] = "do not write"
        (self.home / ".config").symlink_to(self.home)
        with self.assertRaises(ValueError):
            self.run_sync()

# SPDX-License-Identifier: MIT
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_loader("launcher", importlib.machinery.SourceFileLoader("launcher", str(ROOT / "capsule")))
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.environment = patch.dict(os.environ, {"CAPSULE_STATE_DIR": str(self.root / "private"), "DISPLAY": ":0"})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_refuses_state_inside_or_containing_source_checkout(self):
        for path in (ROOT, ROOT / ".state", ROOT.parent):
            with patch.dict(os.environ, {"CAPSULE_STATE_DIR": str(path)}), self.assertRaises(ValueError):
                launcher.state_root()

    def test_stages_spaced_installer_name_outside_the_repository(self):
        source = self.root / "official downloader.exe"
        source.write_bytes(b"MZ test fixture")
        staged = launcher.stage_input(source, ".exe")
        self.assertTrue(staged.startswith("/installers/"))
        private = launcher.state_root() / "installers" / Path(staged).name
        self.assertEqual(private.read_bytes(), source.read_bytes())
        self.assertEqual(private.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("official downloader", staged)

    def test_up_shares_display_gpu_and_private_state_without_host_bus_or_home(self):
        root = launcher.prepare_state()
        with patch.object(launcher, "inspect", return_value=None), patch.object(launcher, "xauthority", return_value=root / "display.cookie"), patch.object(launcher, "engine") as engine, patch.object(launcher.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
            launcher.up()
        command = list(map(str, engine.call_args.args))
        self.assertIn("--device=nvidia.com/gpu=all", command)
        self.assertIn("--userns=keep-id:uid=1000,gid=1000", command)
        self.assertIn(f"{root / 'home'}:/home/capsule:rw", command)
        self.assertNotIn("--network=host", command)
        self.assertFalse(any("/bus:" in item for item in command))
        self.assertNotIn(f"{Path.home()}:/home/capsule:rw", command)
        runtime_mount = next(item for item in command if item.endswith(":/run/user/1000:rw"))
        self.assertTrue(Path(runtime_mount.split(":")[0]).is_relative_to(root / "runtime"))
        self.assertFalse(any("uid=" in item and item.startswith("--tmpfs") for item in command))

    def test_runtime_directories_are_unique_and_private(self):
        root = launcher.prepare_state()
        first = launcher.runtime_directory(root)
        second = launcher.runtime_directory(root)
        self.assertNotEqual(first, second)
        self.assertEqual(first.stat().st_mode & 0o777, 0o700)

    def test_stop_cleans_only_the_container_owned_runtime_directory(self):
        root = launcher.prepare_state()
        own = launcher.runtime_directory(root)
        unrelated = self.root / "unrelated"
        unrelated.mkdir()
        current = {"State": {"Running": False}, "Mounts": [
            {"Destination": "/run/user/1000", "Source": str(own)},
            {"Destination": "/projects", "Source": str(unrelated)},
        ]}
        with patch.object(launcher, "inspect", return_value=current), patch.object(launcher, "engine"), patch("builtins.print"):
            launcher.stop()
        self.assertFalse(own.exists())
        self.assertTrue(unrelated.exists())

    def test_does_not_remove_an_unrelated_container_with_the_same_name(self):
        result = subprocess.CompletedProcess([], 0, stdout=json.dumps([{"State": {"Running": False}, "Config": {"Labels": {}}}]))
        with patch.object(launcher.subprocess, "run", return_value=result), patch.object(launcher, "engine") as engine:
            with self.assertRaises(ValueError):
                launcher.stop()
        engine.assert_not_called()

    def test_snapshot_requires_a_stopped_container(self):
        with patch.object(launcher, "inspect", return_value={"State": {"Running": True}}), self.assertRaises(ValueError):
            launcher.snapshot()

    def test_snapshot_preserves_symlinks_and_records_image_identity(self):
        root = launcher.prepare_state()
        (root / "home/private-state").write_text("test fixture")
        (root / "home/link").symlink_to("private-state")
        metadata = subprocess.CompletedProcess([], 0, stdout=json.dumps([{"Id": "sha256:example"}]))
        with patch.object(launcher, "inspect", return_value=None), patch.object(launcher, "engine", return_value=metadata), patch("builtins.print"):
            launcher.snapshot()
        saved = next((root / "snapshots").iterdir())
        self.assertTrue((saved / "home/link").is_symlink())
        self.assertEqual(json.loads((saved / "snapshot.json").read_text())["image_id"], "sha256:example")


if __name__ == "__main__":
    unittest.main()

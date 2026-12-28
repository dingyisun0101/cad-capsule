# SPDX-License-Identifier: MIT
"""Private GPU refresh fixtures use regular temporary files and a simulated toolkit."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from host import nvidia_cdi as cdi


class PrivateCDITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.tools = self.root / "tooling"
        self.active = self.tools / "cdi/nvidia.yaml"
        self.active.parent.mkdir(parents=True)
        self.backup = self.tools / "nvidia-cdi.previous"
        self.config = self.tools / "containers.conf"
        self.config.write_text(f'[engine]\ncdi_spec_dirs = ["{self.active.parent}"]\n')
        version = self.root / "version"
        version.write_text("2.0\n")
        self.egl = self.root / "libEGL_nvidia.so.2.0"
        self.egl.touch()
        self.old = self.spec(self.root / "libEGL_nvidia.so.1.0")
        self.active.write_text(self.old)
        self.new = self.spec(self.egl)
        self.which = self.enterContext(patch.object(cdi.shutil, "which", side_effect=lambda n: f"/bin/{n}"))
        self.enterContext(patch.dict(os.environ, CONTAINERS_CONF=str(self.config)))
        self.enterContext(patch.object(cdi, "DRIVER_VERSION", version))
        self.enterContext(patch("sys.stderr"))
        self.run = self.enterContext(patch.object(cdi.subprocess, "run", side_effect=self.toolkit))

    @staticmethod
    def spec(source):
        return ("---\nkind: nvidia.com/gpu\ndevices:\n  - name: all\n"
                "    containerEdits: {}\ncontainerEdits:\n  mounts:\n"
                f"    - hostPath: {json.dumps(str(source))}\n")

    def toolkit(self, args, **kwargs):
        self.assertTrue(kwargs["check"])
        self.assertGreater(kwargs["timeout"], 0)
        self.assertEqual(args[:3], ["/bin/nvidia-ctk", "--quiet", "cdi"])
        if args[3] == "generate":
            self.assertEqual(args[4:7], ["--nvidia-cdi-hook-path", "/bin/nvidia-cdi-hook", "--output"])
            candidate = Path(args[-1])
            self.assertEqual(candidate.parent.parent, self.tools)
            self.assertNotEqual(candidate.parent, self.active.parent)
            candidate.write_text(self.new)
        else:
            self.assertEqual(args[3:5], ["list", "--spec-dir"])
            self.assertEqual((Path(args[-1]) / "nvidia.yaml").read_text(), self.new)
            self.assertEqual(self.active.read_text(), self.old)
        return subprocess.CompletedProcess(args, 0, stdout=b"nvidia.com/gpu=all\n")

    def test_private_wrapper_refreshes_once_and_preserves_previous_map(self):
        os.environ.pop("CONTAINERS_CONF")
        self.which.side_effect = lambda n: str(self.tools / "bin/podman") if n == "podman" else f"/bin/{n}"
        cdi.refresh_private_cdi(self.root)
        self.assertEqual(self.active.read_text(), self.new)
        self.assertEqual(self.backup.read_text(), self.old)
        for path in (self.active, self.backup):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        inode = self.active.stat().st_ino
        cdi.refresh_private_cdi(self.root)
        self.assertEqual(self.active.stat().st_ino, inode)
        self.assertEqual(self.run.call_count, 2)
        self.assertEqual(list(self.active.parent.iterdir()), [self.active])

    def test_other_missing_mount_also_triggers_refresh(self):
        self.old = self.new + "    - hostPath: /nonexistent/capsule-mount\n"
        self.active.write_text(self.old)
        cdi.refresh_private_cdi(self.root)
        self.assertEqual(self.active.read_text(), self.new)

    def test_failed_or_invalid_generation_never_replaces_map_or_backup(self):
        self.backup.write_text("previous")
        for candidate in ("bad: [", self.old, self.spec(Path(self.egl.name)),
                          self.new.replace("name: all", "name: other")):
            self.new = candidate
            cdi.refresh_private_cdi(self.root)
            self.assertEqual(self.active.read_text(), self.old)
        for error in (subprocess.TimeoutExpired(["tool"], 30), FileNotFoundError(),
                      subprocess.CalledProcessError(1, ["tool"])):
            self.run.side_effect = error
            cdi.refresh_private_cdi(self.root)
            self.assertEqual(self.active.read_text(), self.old)
        self.assertEqual(self.backup.read_text(), "previous")
        self.assertFalse(list(self.tools.glob(".gpu-*")))

    def test_rejects_candidate_without_resolvable_all_alias(self):
        def unresolved(args, **kwargs):
            result = self.toolkit(args, **kwargs)
            result.stdout = b"nvidia.com/gpu=0\n"
            return result
        self.run.side_effect = unresolved
        cdi.refresh_private_cdi(self.root)
        self.assertEqual(self.active.read_text(), self.old)
        self.assertFalse(self.backup.exists())

    def test_skips_system_podman_and_external_or_linked_configurations(self):
        with patch.dict(os.environ, CONTAINERS_CONF="/etc/containers/containers.conf"):
            cdi.refresh_private_cdi(self.root)
        original = self.config.read_text()
        self.config.write_text('[engine]\ncdi_spec_dirs = ["/etc/cdi"]\n')
        cdi.refresh_private_cdi(self.root)
        self.config.write_text(original)
        external = self.root / "other"
        self.active.rename(external)
        self.active.symlink_to(external)
        cdi.refresh_private_cdi(self.root)
        self.assertTrue(self.active.is_symlink())
        self.active.parent.rename(self.tools / "external")
        self.active.parent.symlink_to(self.tools / "external")
        cdi.refresh_private_cdi(self.root)
        self.assertEqual(external.read_text(), self.old)
        self.run.assert_not_called()

# SPDX-License-Identifier: MIT
"""Private GPU refresh fixtures use temporary maps, no GPU and a simulated toolkit."""
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
from types import SimpleNamespace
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

    def with_node(self, node, shared=False):
        """Build a map with the same current driver library in every test."""
        data = json.dumps([node])
        spec = self.spec(self.egl)
        if shared:
            return spec + f"  deviceNodes: {data}\n"
        return spec.replace("containerEdits: {}", "containerEdits:\n      deviceNodes: " + data)

    def test_same_driver_missing_card_refreshes_once_and_preserves_old_map(self):
        self.old = self.with_node({"path": str(self.root / "card1"), "major": 226, "minor": 1})
        self.new = self.with_node({"path": "/dev/null"})
        self.active.write_text(self.old)
        cdi.refresh_private_cdi(self.root)
        self.assertEqual(self.active.read_text(), self.new)
        self.assertEqual(self.backup.read_text(), self.old)
        cdi.refresh_private_cdi(self.root)
        self.assertEqual(self.run.call_count, 2)

    def test_device_numbers_and_omitted_zero_minor(self):
        device = SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=os.makedev(226, 0))
        with patch.object(Path, "stat", return_value=device):
            entry = {"path": "/dev/dri/card0", "major": 226}
            self.assertTrue(cdi._device_current(entry))
            self.assertTrue(cdi._device_current(dict(entry, minor=0)))
            self.assertFalse(cdi._device_current(dict(entry, minor=1)))
            self.assertFalse(cdi._device_current(dict(entry, major=195)))
            device.st_rdev = os.makedev(226, 128)
            self.assertFalse(cdi._device_current(entry))
            self.assertTrue(cdi._device_current(dict(entry, minor=128)))

    def test_shared_device_uses_host_path_and_rejects_regular_files_and_relative_paths(self):
        entry = {"path": "/dev/container-only", "hostPath": "/dev/null"}
        self.active.write_text(self.with_node(entry, shared=True))
        self.assertTrue(cdi._current(self.active, "2.0"))
        for path in (str(self.egl), str(self.root / "missing"), "relative"):
            self.active.write_text(self.with_node(dict(entry, hostPath=path), shared=True))
            self.assertFalse(cdi._current(self.active, "2.0"))

    def test_reused_card_number_compares_host_pci_link_when_available(self):
        links = self.root / "by-path"
        links.mkdir()
        card0, card1 = self.root / "card0", self.root / "card1"
        card0.touch()
        card1.touch()
        name = "pci-fixture-card"

        def hook(card):
            return {"hooks": [{"args": ["nvidia-cdi-hook", "create-symlinks", "--link",
                                        f"../{card.name}::/dev/dri/by-path/{name}"]}]}

        with patch.object(cdi, "DRM_LINKS", links):
            self.assertTrue(cdi._drm_links_current(hook(card1)))
            (links / name).symlink_to(card0)
            self.assertTrue(cdi._drm_links_current(hook(card0)))
            self.assertFalse(cdi._drm_links_current(hook(card1)))

    def test_bad_generated_device_never_replaces_current_map_or_backup(self):
        self.backup.write_text("previous")
        self.new = self.with_node({"path": str(self.root / "missing")})
        cdi.refresh_private_cdi(self.root)
        self.assertEqual(self.active.read_text(), self.old)
        self.assertEqual(self.backup.read_text(), "previous")
        self.run.assert_called_once()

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

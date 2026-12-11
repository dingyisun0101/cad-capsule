# SPDX-License-Identifier: MIT
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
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
        self.environment = patch.dict(os.environ, {"CAPSULE_STATE_DIR": str(self.root / "private"), "DISPLAY": ":0", "CAPSULE_TZ": "Etc/UTC"})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_refuses_state_inside_or_containing_source_checkout(self):
        for path in (ROOT, ROOT / ".state", ROOT.parent):
            with patch.dict(os.environ, {"CAPSULE_STATE_DIR": str(path)}), self.assertRaises(ValueError):
                launcher.state_root()

    def test_webview_modes_are_forwarded_with_explicit_launcher(self):
        selected = "/home/capsule/prefix/installed launcher.exe"
        for mode in ("--webview-software", "--webview-wine"):
            with self.subTest(mode=mode), patch.object(launcher.shutil, "which", return_value="/fixture/podman"), patch.object(launcher, "execute") as execute, patch.object(sys, "argv", ["capsule", "launch", "--launcher", selected, mode, "--ui-scale", "1.5"]):
                self.assertEqual(launcher.main(), 0)
            execute.assert_called_once_with("capsule-runtime", "launch", "--launcher", selected, mode, "--ui-scale", "1.5")

    def test_conflicting_webview_modes_do_not_start_a_container(self):
        with patch.object(launcher, "execute") as execute, patch.object(sys, "argv", ["capsule", "launch", "--webview-software", "--webview-wine"]), patch("sys.stderr"), self.assertRaises(SystemExit) as result:
            launcher.main()
        self.assertEqual(result.exception.code, 2)
        execute.assert_not_called()

    def test_window_health_mode_is_forwarded(self):
        for mode in ('suppress', 'restore'):
            with patch.object(sys, 'argv', ['capsule', 'window-health', mode]), patch.object(launcher.shutil, 'which', return_value='/fixture/podman'), patch.object(launcher, 'execute') as execute:
                self.assertEqual(launcher.main(), 0)
                execute.assert_called_once_with('capsule-runtime', 'window-health', mode)

    def test_scripting_arguments_are_forwarded_without_shell_or_host_path_changes(self):
        arguments = ['install', 'Example', '--wheelhouse', '/projects/my wheels', '--offline']
        with patch.object(sys, 'argv', ['capsule', 'python', *arguments]), patch.object(launcher.shutil, 'which', return_value='/fixture/podman'), patch.object(launcher, 'execute') as execute:
            self.assertEqual(launcher.main(), 0)
        execute.assert_called_once_with('capsule-python', *arguments)

    def test_material_arguments_are_forwarded_without_launching_fusion(self):
        arguments = ['download', '--timeout', '1200']
        with patch.object(sys, 'argv', ['capsule', 'materials', *arguments]), patch.object(launcher.shutil, 'which', return_value='/fixture/podman'), patch.object(launcher, 'execute') as execute:
            self.assertEqual(launcher.main(), 0)
        execute.assert_called_once_with('capsule-materials', *arguments)

    def test_new_design_enable_and_disable_are_forwarded(self):
        for mode in ("--new-design-bridge", "--native-new-design"):
            with self.subTest(mode=mode), patch.object(launcher.shutil, "which", return_value="/fixture/podman"), patch.object(launcher, "execute") as execute, patch.object(sys, "argv", ["capsule", "launch", mode, "--ui-scale", "1.75"]):
                self.assertEqual(launcher.main(), 0)
            execute.assert_called_once_with("capsule-runtime", "launch", "--ui-scale", "1.75", mode)

    def test_invalid_ui_scale_does_not_start_a_container(self):
        for value in ("nan", "inf", "0", "4.1"):
            with patch.object(launcher.shutil, "which", return_value="/fixture/podman"), patch.object(launcher, "execute") as execute, patch.object(sys, "argv", ["capsule", "launch", "--ui-scale", value]), patch("sys.stderr"):
                self.assertEqual(launcher.main(), 1)
            execute.assert_not_called()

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
        self.assertIn("TZ=Etc/UTC", command)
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

    def test_host_callback_preserves_uri_and_does_not_start_a_container(self):
        uri = "adskidmgr:/login?code=EXAMPLE&state=a%26b%3D1;$(example)"
        with patch.object(launcher, "inspect", return_value={"State": {"Running": True}}), patch.object(launcher, "engine") as engine, patch.object(launcher, "up") as up:
            launcher.host_callback(uri)
        self.assertEqual(engine.call_args.args, ("exec", launcher.NAME, "capsule-runtime", "callback", uri))
        self.assertTrue(engine.call_args.kwargs["capture_output"])
        up.assert_not_called()
        saved = (launcher.state_root() / "host-callback-status.json").read_text()
        self.assertEqual(json.loads(saved)["state"], "forwarded-to-wine")
        self.assertNotIn("EXAMPLE", saved)
        with patch.object(launcher, "inspect", return_value=None), patch.object(launcher, "engine") as engine, self.assertRaises(ValueError):
            launcher.host_callback(uri)
        engine.assert_not_called()
        self.assertEqual(json.loads((launcher.state_root() / "host-callback-status.json").read_text())["state"], "container-not-running")

    def test_host_browser_enable_disable_preserves_other_associations(self):
        config_home = self.root / "config"
        data_home = self.root / "data"
        config_home.mkdir()
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config_home), "XDG_DATA_HOME": str(data_home)}), patch.object(launcher, "inspect", return_value=None), patch.object(launcher.shutil, "which", return_value="/test/chrome"), patch("builtins.print"):
            with patch.object(launcher, "run", return_value=subprocess.CompletedProcess([], 0, stdout="previous.desktop\n")):
                launcher.configure_host_browser(True)
            settings = json.loads((launcher.state_root() / "host-browser.json").read_text())
            desktop = Path(settings["desktop_file"])
            self.assertIn("%u", desktop.read_text())
            self.assertIn("x-scheme-handler/adsk.idmgr", desktop.read_text())
            (config_home / "mimeapps.list").write_text(f"[Default Applications]\nx-scheme-handler/adskidmgr={desktop.name};\nx-scheme-handler/https=google-chrome.desktop;\n")
            with patch.object(launcher, "run", return_value=subprocess.CompletedProcess([], 0, stdout=desktop.name + "\n")) as run:
                launcher.configure_host_browser(False)
            restore = [call.args[0] for call in run.call_args_list if call.args[0][1] == "default"]
            self.assertEqual(len(restore), 2)
            self.assertTrue(all(call[2] == "previous.desktop" for call in restore))
            self.assertIn("google-chrome.desktop", (config_home / "mimeapps.list").read_text())
            self.assertNotIn(desktop.name, (config_home / "mimeapps.list").read_text())
            self.assertFalse(desktop.exists())

    @unittest.skipUnless(shutil.which("gio") and shutil.which("update-desktop-database"), "desktop registration tools not installed")
    def test_real_gio_discovers_host_handler_after_cache_refresh(self):
        probe = subprocess.run(["/usr/bin/python3", "-c", "from gi.repository import Gio"], capture_output=True)
        if probe.returncode:
            self.skipTest("System Python GObject bindings not installed")
        empty = self.root / "empty-system"
        empty.mkdir()
        environment = {"HOME": str(self.root), "XDG_CONFIG_HOME": str(self.root / "config"),
                       "XDG_DATA_HOME": str(self.root / "data"), "XDG_CONFIG_DIRS": str(empty),
                       "XDG_DATA_DIRS": str(empty), "XDG_CURRENT_DESKTOP": "X-Generic",
                       "CAPSULE_CHROME": sys.executable, "LC_ALL": "C.UTF-8"}
        with patch.dict(os.environ, environment), patch.object(launcher, "inspect", return_value=None), patch("builtins.print"):
            launcher.configure_host_browser(True)
            try:
                settings = json.loads((launcher.state_root() / "host-browser.json").read_text())
                desktop = Path(settings["desktop_file"]).name
                for scheme in ("adskidmgr", "adsk.idmgr"):
                    result = subprocess.run(["gio", "mime", f"x-scheme-handler/{scheme}"], capture_output=True, text=True, check=True)
                    self.assertIn(desktop, result.stdout.partition("Registered applications:")[2])
                    visible = subprocess.run(["/usr/bin/python3", "-c",
                        "import sys; from gi.repository import Gio; app=Gio.AppInfo.get_default_for_uri_scheme(sys.argv[1]); assert app and app.supports_uris() and app.should_show()", scheme], capture_output=True)
                    self.assertEqual(visible.returncode, 0, "GIO's chooser must be able to show the callback handler")
            finally:
                launcher.configure_host_browser(False)


if __name__ == "__main__":
    unittest.main()

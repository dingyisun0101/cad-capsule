# SPDX-License-Identifier: MIT
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from host import browser_bridge as bridge

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("browser_runtime", ROOT / "container/runtime.py")
runtime = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runtime)


class BrowserBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.runtime = self.root / "run"
        self.runtime.mkdir(mode=0o700)
        self.path = self.runtime / "host-browser.sock"
        self.environment = patch.dict(os.environ, {"HOME": str(self.home), "XDG_RUNTIME_DIR": str(self.runtime),
                                                  "WINEPREFIX": str(self.home / ".local/share/cad-capsule/wineprefix")})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def start_server(self):
        self.thread = threading.Thread(target=bridge.serve, args=(self.path, self.home, "/test/google-chrome"), daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        for _ in range(100):
            if self.path.exists():
                try:
                    if bridge.exchange(self.path, {"ping": True}):
                        return
                except OSError:
                    pass
            time.sleep(0.01)
        self.fail("Unix browser relay did not start")

    def stop_server(self):
        self.path.unlink(missing_ok=True)
        self.thread.join(timeout=2)
        self.assertFalse(self.thread.is_alive())

    def test_actual_runtime_socket_preserves_url_and_never_uses_a_shell(self):
        config = self.home / ".config/cad-capsule/browser.json"
        config.parent.mkdir(parents=True)
        config.write_text('{"mode":"host-chrome"}')
        uri = "https://accounts.autodesk.com/authorize?state=EXAMPLE%26x%3D1&code_challenge=EXAMPLE;$(example)"
        with patch.object(bridge.subprocess, "Popen") as launch:
            self.start_server()
            runtime.browser(uri)
            self.assertEqual(launch.call_args.args[0], ["/test/google-chrome", "--new-tab", uri])
            self.assertNotIn("shell", launch.call_args.kwargs)
            saved = (self.runtime / "host-browser-status.json").read_text()
            self.assertNotIn("EXAMPLE", saved)
            self.assertNotIn("authorize", saved)
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o700)

    def test_socket_rejects_commands_and_non_browser_urls(self):
        with patch.object(bridge.subprocess, "Popen") as launch:
            self.start_server()
            for request in ({"command": "example"}, {"url": "file:///etc/passwd"}, {"url": "javascript:example"}, {"url": "https://example.com/\n"}):
                self.assertFalse(bridge.exchange(self.path, request))
            launch.assert_not_called()

    def test_installed_signin_file_maps_only_to_shared_private_home(self):
        relative = Path(".local/share/cad-capsule/wineprefix/drive_c/users/capsule/AppData/Local/Autodesk/webdeploy/production/version/Autodesk Identity Manager/html/sign_in.html")
        target = self.home / relative
        target.parent.mkdir(parents=True)
        target.write_text("Original sign-in routing test fixture")
        uri = (Path("/home/capsule") / relative).as_uri() + "?state=EXAMPLE%26x%3D1#fragment?literal"
        self.assertEqual(bridge.host_url(uri, self.home), target.as_uri() + "?state=EXAMPLE%26x%3D1#fragment?literal")
        for value in ("file:///etc/passwd", "file://remote/home/capsule/anything", "file:///home/capsule/../etc/passwd"):
            with self.assertRaises((ValueError, OSError)):
                bridge.host_url(value, self.home)
        target.unlink()
        target.symlink_to(Path(__file__).resolve())
        with self.assertRaises(ValueError):
            bridge.host_url(uri, self.home)

    def test_internal_browser_remains_available(self):
        with patch.object(runtime.os, "execvp") as launch:
            runtime.browser("https://accounts.autodesk.com/")
        self.assertEqual(launch.call_args.args[0], "firefox")
        self.assertEqual(launch.call_args.args[1][-1], "https://accounts.autodesk.com/")

    def test_runtime_rejects_arbitrary_local_files(self):
        with patch.object(runtime.os, "execvp") as launch:
            with self.assertRaises(ValueError):
                runtime.browser(Path(__file__).resolve().as_uri())
        launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: MIT
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("runtime", ROOT / "container/runtime.py")
runtime = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runtime)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.prefix = self.home / "prefix"
        self.prefix.mkdir()
        self.environment = patch.dict(os.environ, {"HOME": str(self.home), "WINEPREFIX": str(self.prefix),
                                                  "XDG_CACHE_HOME": str(self.home / ".cache")})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        # These fixtures have no compiled Windows helper. Its subprocess
        # contract and failure ordering are covered separately below.
        preparation = patch.object(runtime, "prepare_shell_folders")
        self.shell_folders = preparation.start()
        self.addCleanup(preparation.stop)

    def initialized(self):
        (self.prefix / "system.reg").write_text("test registry fixture")

    def product(self, version):
        folder = self.prefix / "drive_c/users/capsule/AppData/Local/Autodesk/webdeploy/production" / version
        folder.mkdir(parents=True)
        for name in ("FusionLauncher.exe", "FusionLauncher.exe.ini", "Fusion360.exe"):
            (folder / name).write_text("test fixture, not vendor content")
        target = "C:\\" + str((folder / "Fusion360.exe").relative_to(self.prefix / "drive_c")).replace("/", "\\")
        (folder / "FusionLauncher.exe.ini").write_text('[Launcher]\ncmd = ""' + target + '""\n', encoding="utf-16")
        return folder / "FusionLauncher.exe"

    def component_fixture(self, payload):
        folder = self.home / "runner/lib/wine/x86_64-windows"
        folder.mkdir(parents=True)
        name = "wine-mono-1.2.3-x86.msi"
        metadata = name.encode("utf-16le") + b"\0\0" + hashlib.sha256(payload).hexdigest().encode()
        (folder / "appwiz.cpl").write_bytes(metadata)
        return self.home / "runner", name

    def test_window_health_policy_is_explicit_persistent_and_reversible(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(runtime.main(['window-health', 'suppress']), 0)
            marker = runtime.state_dir() / 'suppress-fusion-ping'
            self.assertTrue(marker.is_file())
            self.assertEqual(runtime.main(['window-health', 'restore']), 0)
            self.assertFalse(marker.exists())

    def test_new_design_addin_can_be_enabled_and_disabled_without_changing_other_files(self):
        launcher = self.product("test-version")
        template = ROOT / "container/new_design_bridge.py"
        with patch.object(runtime, "NEW_DESIGN_TEMPLATE", template), contextlib.redirect_stdout(io.StringIO()):
            runtime.configure_new_design_bridge(launcher, True)
            folder = self.prefix / "drive_c/users/capsule/AppData/Roaming/Autodesk/Autodesk Fusion 360/API/AddIns/CadCapsuleNewDesign"
            manifest = folder / "CadCapsuleNewDesign.manifest"
            self.assertTrue(json.loads(manifest.read_text())["runOnStartup"])
            self.assertEqual((folder / "CadCapsuleNewDesign.py").read_bytes(), template.read_bytes())
            sentinel = folder / "events.jsonl"
            sentinel.write_text("preserve diagnostic history")
            runtime.configure_new_design_bridge(launcher, False)
            self.assertFalse(json.loads(manifest.read_text())["runOnStartup"])
            self.assertEqual(sentinel.read_text(), "preserve diagnostic history")

    def test_new_design_addin_refuses_to_replace_an_unrelated_addin(self):
        launcher = self.product("test-version")
        folder = self.prefix / "drive_c/users/capsule/AppData/Roaming/Autodesk/Autodesk Fusion 360/API/AddIns/CadCapsuleNewDesign"
        folder.mkdir(parents=True)
        manifest = folder / "CadCapsuleNewDesign.manifest"
        manifest.write_text('{"id":"unrelated-original-fixture"}')
        with self.assertRaises(ValueError):
            runtime.configure_new_design_bridge(launcher, True)
        self.assertEqual(json.loads(manifest.read_text())["id"], "unrelated-original-fixture")

    def component_response(self, payload):
        class Response(io.BytesIO):
            def geturl(self):
                return "https://dl.winehq.org/wine/test-component"
        return Response(payload)

    def test_verified_component_cache_does_not_require_network(self):
        payload = b"Original component test fixture"
        root, name = self.component_fixture(payload)
        cache = self.home / ".cache/wine"
        cache.mkdir(parents=True)
        (cache / name).write_bytes(payload)
        with patch.object(runtime.urllib.request, "urlopen") as download:
            runtime.prepare_components(root)
        download.assert_not_called()

    def test_component_download_is_verified_and_cached_atomically(self):
        payload = b"Original component test fixture"
        root, name = self.component_fixture(payload)
        with patch.object(runtime.urllib.request, "urlopen", return_value=self.component_response(payload)), contextlib.redirect_stdout(io.StringIO()):
            runtime.prepare_components(root)
        self.assertEqual((self.home / ".cache/wine" / name).read_bytes(), payload)
        self.assertEqual(list((self.home / ".cache/wine").glob("*.part")), [])

    def test_component_hash_mismatch_is_rejected_without_a_cache_entry(self):
        root, name = self.component_fixture(b"Expected component fixture")
        with patch.object(runtime.urllib.request, "urlopen", return_value=self.component_response(b"Mismatched fixture")), contextlib.redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
            runtime.prepare_components(root)
        self.assertFalse((self.home / ".cache/wine" / name).exists())
        self.assertEqual(list((self.home / ".cache/wine").glob("*.part")), [])

    def test_partial_registry_does_not_skip_failed_prefix_initialization(self):
        def fail_boot(*arguments, **kwargs):
            self.initialized()  # Wine can create this file before setup finishes.
            return subprocess.CompletedProcess([], 1)
        with patch.object(runtime, "prepare_components"), patch.object(runtime, "wine", side_effect=fail_boot), self.assertRaises(ValueError):
            runtime.initialize()
        self.assertFalse(runtime.prefix_ready())
        with patch.object(runtime, "prepare_components"), patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 0)) as wine:
            runtime.initialize()
        self.assertEqual(wine.call_args_list[0].args, ("wineboot", "--update"))
        self.assertTrue(runtime.prefix_ready())

    def test_completed_prefix_does_not_wait_for_registry_autosave(self):
        with patch.object(runtime, "prepare_components"), patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 0)):
            runtime.initialize()
        self.assertFalse((self.prefix / "system.reg").exists())
        self.assertTrue(runtime.prefix_ready())

    def test_shortcut_preflight_failure_does_not_mark_initialization_complete(self):
        self.shell_folders.side_effect = ValueError("original folder failure fixture")
        with patch.object(runtime, "prepare_components"), patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 0)), self.assertRaises(ValueError):
            runtime.initialize()
        self.assertFalse(runtime.prefix_ready())

    def test_shortcut_preflight_failure_prevents_vendor_launch(self):
        program = self.product("installed")
        self.shell_folders.side_effect = ValueError("original folder failure fixture")
        with patch.object(runtime, "wine") as wine, self.assertRaises(ValueError):
            runtime.launch(str(program))
        wine.assert_not_called()

    def test_callback_preserves_complete_uri_and_prefix_without_a_shell(self):
        self.initialized()
        uri = "adskidmgr:/login?code=EXAMPLE&state=a%26b%3D%25;$(echo+example)"
        with patch.object(runtime.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            runtime.callback(uri)
        self.assertEqual(run.call_args.args[0], ["wine", "start", uri])
        self.assertEqual(run.call_args.kwargs["env"]["WINEPREFIX"], str(self.prefix))
        self.assertNotIn("shell", run.call_args.kwargs)

    def test_single_and_double_slash_callback_forms_are_preserved(self):
        for uri in ("adskidmgr:/login?code=EXAMPLE", "adskidmgr://login?code=EXAMPLE", "adsk.idmgr:/login?code=EXAMPLE"):
            self.assertEqual(runtime.validate_url(uri, runtime.CALLBACK_SCHEMES), uri)

    def test_callback_requires_registration_in_the_existing_prefix(self):
        with patch.object(runtime, "wine") as wine:
            with self.assertRaises(ValueError):
                runtime.callback("adskidmgr:/login?code=EXAMPLE")
            wine.assert_not_called()
        self.initialized()
        with patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 1)) as wine:
            with self.assertRaises(ValueError):
                runtime.callback("adskidmgr:/login?code=EXAMPLE")
            self.assertEqual(wine.call_count, 2)

    def test_callback_recognizes_vendor_per_user_registration(self):
        self.initialized()
        uri = "adsk.idmgr:/login?code=EXAMPLE&state=EXAMPLE"
        with patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 0)) as wine:
            runtime.callback(uri)
        self.assertEqual(wine.call_args_list[0].args, ("reg", "query", r"HKCU\Software\Classes\adsk.idmgr\shell\open\command", "/ve"))
        self.assertEqual(wine.call_args_list[1].args, ("reg", "copy", r"HKCU\Software\Classes\adsk.idmgr", r"HKCR\adsk.idmgr", "/s", "/f"))
        self.assertEqual(wine.call_args_list[2].args, ("start", uri))

    def test_callback_does_not_launch_if_registry_copy_fails(self):
        self.initialized()
        with patch.object(runtime, "wine", side_effect=[subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 1)]) as wine, self.assertRaises(ValueError):
            runtime.callback("adskidmgr:/login?code=EXAMPLE")
        self.assertEqual(wine.call_count, 2)

    def test_long_callback_fallback_uses_exact_registered_executable_and_one_url(self):
        self.initialized()
        program = self.prefix / "drive_c/vendor/Identity Manager.exe"
        program.parent.mkdir(parents=True)
        program.write_text("Original executable path fixture")
        uri = "adskidmgr:/login?code=EXAMPLE&state=" + "a%26b%3D" * 400
        registration = b'    (Default)    REG_SZ    "C:\\vendor\\Identity Manager.exe" "%1"\r\n'
        replies = [subprocess.CompletedProcess([],0), subprocess.CompletedProcess([],0), subprocess.CompletedProcess([],1), subprocess.CompletedProcess([],0,stdout=registration), subprocess.CompletedProcess([],0)]
        with patch.object(runtime, "wine", side_effect=replies) as wine, patch.object(runtime.subprocess, "run", return_value=subprocess.CompletedProcess([],0,stdout=str(program)+'\n')):
            runtime.callback(uri)
        self.assertEqual(wine.call_args.args, ("start", "/unix", str(program), uri))

    def test_callback_fallback_rejects_unrecognized_command_arguments(self):
        registration = b'    (Default)    REG_SZ    "C:\\vendor\\Identity.exe" --unexpected "%1"\r\n'
        with patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([],0,stdout=registration)) as wine, self.assertRaises(ValueError):
            runtime.registered_callback_launch(r"HKCR\adskidmgr", "adskidmgr:/login?code=EXAMPLE")
        self.assertEqual(wine.call_count,1)

    def test_rejects_other_protocols_and_control_characters(self):
        for uri in ("file:///etc/passwd", "https://example.com/", "adskidmgr:/login\ncode=EXAMPLE", "adskidmgr:/x\0", ""):
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                runtime.validate_url(uri, {"adskidmgr"})

    def test_failed_callback_does_not_print_the_authentication_url(self):
        self.initialized()
        errors = io.StringIO()
        with patch.object(runtime, "callback_registered", return_value=True), patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 1)), contextlib.redirect_stderr(errors):
            code = runtime.main(["callback", "adskidmgr:/login?code=EXAMPLE_PRIVATE"])
        self.assertEqual(code, 1)
        self.assertNotIn("EXAMPLE_PRIVATE", errors.getvalue())

    def test_partial_deployment_is_not_a_launcher(self):
        path = self.product("partial")
        (path.parent / "FusionLauncher.exe.ini").unlink()
        self.assertEqual(runtime.launch_candidates(), [])

    def test_multiple_versions_require_explicit_selection_without_a_shortcut(self):
        self.product("old")
        selected = self.product("new")
        with self.assertRaises(ValueError):
            runtime.launch()
        with patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 0)) as wine:
            self.assertEqual(runtime.launch(str(selected)), 0)
        self.assertEqual(wine.call_args.args, (str(selected),))

    def test_installer_shortcut_precedes_versioned_fallback(self):
        self.product("old")
        self.product("new")
        shortcut = self.prefix / "drive_c/users/capsule/Desktop/Autodesk Fusion.lnk"
        shortcut.parent.mkdir(parents=True)
        shortcut.write_text("test fixture")
        with patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 0)) as wine:
            runtime.launch()
        self.assertEqual(wine.call_args.args, ("start", "/unix", str(shortcut)))

    def test_split_vendor_launcher_uses_its_utf16_configuration(self):
        target = self.product("application")
        launcher = self.product("thin-launcher")
        (launcher.parent / "Fusion360.exe").unlink()
        launcher.with_suffix(".exe.ini").write_bytes(target.with_suffix(".exe.ini").read_bytes())
        target.unlink()
        self.assertEqual(runtime.launch_candidates(), [launcher])
        self.assertEqual(runtime.launcher_target(launcher), target.parent / "Fusion360.exe")

    def test_stale_or_argument_bearing_launcher_target_is_not_selected(self):
        launcher = self.product("launcher")
        configuration = launcher.with_suffix(".exe.ini")
        original = configuration.read_text(encoding="utf-16")
        configuration.write_text(original.rstrip() + ' --unrecognized\n', encoding="utf-16")
        self.assertEqual(runtime.launch_candidates(), [])
        configuration.write_text(original, encoding="utf-16")
        (launcher.parent / "Fusion360.exe").unlink()
        self.assertEqual(runtime.launch_candidates(), [])

    def test_launcher_metadata_cannot_select_an_executable_outside_its_production_root(self):
        launcher = self.product("launcher")
        outside = self.prefix / "drive_c/unrelated/Fusion360.exe"
        outside.parent.mkdir()
        outside.write_text("preserve original unrelated fixture")
        launcher.with_suffix(".exe.ini").write_text('[Launcher]\ncmd = "C:\\unrelated\\Fusion360.exe"\n')
        self.assertEqual(runtime.launch_candidates(), [])

    def test_webview_environments_reach_child_and_do_not_persist(self):
        program = self.product("original fixture with spaces")
        commands = self.home / "commands"
        commands.mkdir()
        record = self.home / "child-environment.jsonl"
        receiver = commands / "wine"
        receiver.write_text(
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys\n"
            "keys = ['QTWEBENGINE_CHROMIUM_FLAGS', 'QT_QUICK_BACKEND', 'QT_SCALE_FACTOR', 'WINEDLLOVERRIDES', 'WINEPREFIX', 'QTWEBENGINE_DISABLE_SANDBOX', 'QSG_RHI_BACKEND', 'QT_OPENGL']\n"
            "data = {'arguments': sys.argv[1:], 'environment': {key: os.environ.get(key) for key in keys}}\n"
            "with pathlib.Path(os.environ['CAPSULE_TEST_RECORD']).open('a') as output:\n"
            "    output.write(json.dumps(data) + '\\n')\n"
        )
        receiver.chmod(0o700)
        before = {p.relative_to(self.prefix): p.read_bytes() for p in self.prefix.rglob('*') if p.is_file()}
        with patch.dict(os.environ, {"PATH": str(commands) + os.pathsep + os.environ["PATH"],
                                     "CAPSULE_TEST_RECORD": str(record),
                                     "QTWEBENGINE_CHROMIUM_FLAGS": "--fixture-original",
                                     "QT_QUICK_BACKEND": "fixture-original",
                                     "QT_SCALE_FACTOR": "1.25",
                                     "QTWEBENGINE_DISABLE_SANDBOX": "0",
                                     "QSG_RHI_BACKEND": "fixture-original",
                                     "QT_OPENGL": "fixture-original",
                                     "WINEDLLOVERRIDES": "fixture-original"}), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(runtime.main(["launch", "--launcher", str(program), "--webview-software", "--ui-scale", "1.5"]), 0)
            self.assertEqual(runtime.main(["launch", "--launcher", str(program), "--webview-wine", "--ui-scale", "1.5"]), 0)
            self.assertEqual(runtime.launch(str(program)), 0)
            self.assertEqual(runtime.wine("--version").returncode, 0)
            self.assertEqual(os.environ["QTWEBENGINE_CHROMIUM_FLAGS"], "--fixture-original")
        calls = [json.loads(line) for line in record.read_text().splitlines()]
        registry = [call for call in calls if call["arguments"][0] == "reg"]
        self.assertEqual([call["arguments"] for call in registry], [
            ["reg", "add", r"HKCU\Control Panel\Desktop", "/v", "LogPixels", "/t", "REG_DWORD", "/d", "144", "/f"]
        ] * 2)
        children = [call for call in calls if call["arguments"][0] != "reg"]
        self.assertEqual(children[0]["arguments"], [str(program)])
        self.assertEqual(children[0]["environment"], {
            "QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu", "QT_QUICK_BACKEND": "software", "QT_SCALE_FACTOR": "",
            "WINEDLLOVERRIDES": "fixture-original", "WINEPREFIX": str(self.prefix),
            "QTWEBENGINE_DISABLE_SANDBOX": "0", "QSG_RHI_BACKEND": "fixture-original", "QT_OPENGL": "fixture-original"})
        self.assertEqual(children[1]["environment"], {
            "QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu", "QT_QUICK_BACKEND": "", "QT_SCALE_FACTOR": "",
            "WINEDLLOVERRIDES": "fixture-original", "WINEPREFIX": str(self.prefix),
            "QTWEBENGINE_DISABLE_SANDBOX": "1", "QSG_RHI_BACKEND": "opengl", "QT_OPENGL": "desktop"})
        for child in children[2:]:
            self.assertEqual(child["environment"]["QTWEBENGINE_CHROMIUM_FLAGS"], "--fixture-original")
            self.assertEqual(child["environment"]["QT_QUICK_BACKEND"], "fixture-original")
            self.assertEqual(child["environment"]["QT_SCALE_FACTOR"], "1.25")
            self.assertEqual(child["environment"]["QTWEBENGINE_DISABLE_SANDBOX"], "0")
            self.assertEqual(child["environment"]["QSG_RHI_BACKEND"], "fixture-original")
            self.assertEqual(child["environment"]["QT_OPENGL"], "fixture-original")
        self.assertEqual(before, {p.relative_to(self.prefix): p.read_bytes() for p in self.prefix.rglob('*') if p.is_file()})

    def test_native_dpi_failure_does_not_launch_an_application(self):
        program = self.product("installed")
        with patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 1)) as wine, self.assertRaises(ValueError):
            runtime.launch(str(program), ui_scale=3)
        wine.assert_called_once_with("reg", "add", r"HKCU\Control Panel\Desktop", "/v", "LogPixels",
                                     "/t", "REG_DWORD", "/d", "288", "/f", capture=True)

    def test_conflicting_webview_modes_do_not_start_wine(self):
        with patch.object(runtime, "wine") as wine, self.assertRaises(ValueError):
            runtime.launch(webview_software=True, webview_wine=True)
        wine.assert_not_called()
        with patch.object(runtime, "wine") as wine, contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as result:
            runtime.main(["launch", "--webview-software", "--webview-wine"])
        self.assertEqual(result.exception.code, 2)
        wine.assert_not_called()

    def test_installed_cpp_runtime_policy_is_scoped_to_fusion_and_preserves_user_choice(self):
        program = self.product("installed")
        (program.parent / "msvcp140.dll").write_bytes(b"MZ original library fixture")
        key = r"HKCU\Software\Wine\AppDefaults\Fusion360.exe\DllOverrides"
        replies = [subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 0)]
        with patch.object(runtime, "wine", side_effect=replies) as wine:
            self.assertEqual(runtime.launch(str(program)), 0)
        self.assertEqual(wine.call_args_list[1].args,
                         ("reg", "add", key, "/v", "msvcp140", "/t", "REG_SZ", "/d", "native,builtin", "/f"))
        with patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 0)) as wine:
            runtime.configure_fusion_cpp_runtime()
        self.assertEqual(wine.call_count, 1)  # An existing user override is read, never replaced.

    def test_cpp_policy_failure_does_not_launch_an_application(self):
        program = self.product("installed")
        (program.parent / "msvcp140.dll").write_bytes(b"MZ original library fixture")
        with patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 1)) as wine, self.assertRaises(ValueError):
            runtime.launch(str(program))
        self.assertEqual(wine.call_count, 2)
        self.assertTrue(all(call.args[0] == "reg" for call in wine.call_args_list))

    def test_invalid_ui_scale_does_not_start_wine_or_change_registry(self):
        for value in ("nan", "inf", "0", "4.1"):
            with patch.object(runtime, "wine") as wine, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(runtime.main(["launch", "--ui-scale", value]), 1)
            wine.assert_not_called()

    def test_bootstrap_success_is_recorded_without_claiming_install_success(self):
        path = self.home / "user supplied installer.exe"
        path.write_bytes(b"MZ test installer fixture")
        output = io.StringIO()
        with patch.object(runtime, "checked_input", return_value=path), patch.object(runtime, "initialize"), patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 0)) as wine, contextlib.redirect_stdout(output):
            self.assertEqual(runtime.install(str(path), ["--", "--process", "update"]), 0)
        self.assertEqual(wine.call_args.args, (path, "--process", "update"))
        self.assertEqual(wine.call_args.kwargs["cwd"], str(self.home))
        record = json.loads((runtime.state_dir() / "installation.json").read_text())
        self.assertEqual(record["state"], "bootstrap-exited")
        self.assertNotIn("installed", record)
        with patch.object(runtime, "callback_registered", return_value=False), contextlib.redirect_stdout(io.StringIO()) as output:
            runtime.status()
        self.assertFalse(json.loads(output.getvalue())["installation_verified"])

    @unittest.skipUnless(shutil.which("xdg-mime"), "xdg-utils not installed on this test host")
    def test_real_xdg_mime_resolves_both_routes_from_private_configuration(self):
        applications = self.home / ".local/share/applications"
        applications.mkdir(parents=True)
        for desktop in (ROOT / "container").glob("*.desktop"):
            # xdg-mime requires the Exec binary to exist. Container entry points
            # are absent on a source-test host; no application is executed here.
            content = desktop.read_text()
            for name in ("capsule-browser", "capsule-callback"):
                content = content.replace(f"/usr/local/bin/{name}", sys.executable)
            (applications / desktop.name).write_text(content)
        runtime.register()
        empty = self.home / "empty-system-config"
        empty.mkdir()
        environment = os.environ | {
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_DATA_HOME": str(self.home / ".local/share"),
            "XDG_CURRENT_DESKTOP": "X-Generic",
            "XDG_CONFIG_DIRS": str(empty),
            "XDG_DATA_DIRS": str(empty),
        }
        for scheme, expected in (("adskidmgr", "capsule-callback.desktop"), ("adsk.idmgr", "capsule-callback.desktop"), ("https", "capsule-browser.desktop")):
            result = subprocess.run(["xdg-mime", "query", "default", f"x-scheme-handler/{scheme}"],
                                    env=environment, check=True, capture_output=True, text=True)
            self.assertEqual(result.stdout.strip(), expected)

    def dxvk_archive(self, duplicate=False):
        archive = self.home / "dxvk.tar.gz"
        with tarfile.open(archive, "w:gz") as output:
            for architecture in ("x32", "x64"):
                for name in ("d3d11.dll", "dxgi.dll"):
                    content = b"MZ test DLL fixture"
                    info = tarfile.TarInfo(f"dxvk-example/{architecture}/{name}")
                    info.size = len(content)
                    output.addfile(info, io.BytesIO(content))
            if duplicate:
                info = tarfile.TarInfo("dxvk-example/x64/d3d11.dll")
                info.size = 2
                output.addfile(info, io.BytesIO(b"MZ"))
        return archive

    def test_dxvk_scopes_overrides_and_preserves_builtin_symlink_targets(self):
        self.initialized()
        outside = self.home / "builtin.dll"
        outside.write_bytes(b"preserve this original fixture")
        destination = self.prefix / "drive_c/windows/system32/d3d11.dll"
        destination.parent.mkdir(parents=True)
        destination.symlink_to(outside)
        archive = self.dxvk_archive()
        with patch.object(runtime, "checked_input", return_value=archive), patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 0)) as wine, contextlib.redirect_stdout(io.StringIO()):
            runtime.install_dxvk(str(archive))
        self.assertFalse(destination.is_symlink())
        self.assertEqual(outside.read_bytes(), b"preserve this original fixture")
        key = r"HKCU\Software\Wine\AppDefaults\Fusion360.exe\DllOverrides"
        self.assertEqual(len(wine.call_args_list), 2)
        self.assertEqual([call.args[2] for call in wine.call_args_list], [key, key])
        self.assertEqual({call.args[4] for call in wine.call_args_list}, {"d3d11", "dxgi"})

    def test_duplicate_archive_entries_are_rejected_before_changing_the_prefix(self):
        self.initialized()
        archive = self.dxvk_archive(duplicate=True)
        with patch.object(runtime, "checked_input", return_value=archive), self.assertRaises(ValueError):
            runtime.install_dxvk(str(archive))
        self.assertFalse((self.prefix / "drive_c/windows").exists())


class ShellFolderTests(unittest.TestCase):
    def test_original_helper_is_bounded_and_uses_the_current_wine_prefix(self):
        with tempfile.TemporaryDirectory() as directory:
            helper = Path(directory) / "original helper.exe"
            helper.write_text("original fixture")
            with patch.object(runtime, "SHELL_FOLDERS", helper), patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 0)) as wine:
                runtime.prepare_shell_folders()
            wine.assert_called_once_with(helper, capture=True, timeout=60)

    def test_missing_or_failing_helper_does_not_silently_skip_the_repair(self):
        with tempfile.TemporaryDirectory() as directory:
            helper = Path(directory) / "original helper.exe"
            with patch.object(runtime, "SHELL_FOLDERS", helper), patch.object(runtime, "wine") as wine, self.assertRaises(ValueError):
                runtime.prepare_shell_folders()
            wine.assert_not_called()
            helper.write_text("original fixture")
            with patch.object(runtime, "SHELL_FOLDERS", helper), patch.object(runtime, "wine", return_value=subprocess.CompletedProcess([], 1)), self.assertRaises(ValueError):
                runtime.prepare_shell_folders()


if __name__ == "__main__":
    unittest.main()

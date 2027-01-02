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

    def test_window_overlay_control_stages_only_the_project_helper(self):
        for mode in ("enable", "disable"):
            with self.subTest(mode=mode), patch.object(launcher, "up"), patch.object(launcher, "engine") as engine, \
                    patch.object(launcher.shutil, "which", return_value="/fixture/podman"), \
                    patch.object(sys, "argv", ["capsule", "window-overlays", mode]):
                self.assertEqual(launcher.main(), 0)
                script, = (launcher.state_root() / "installers").glob("*.py")
                self.assertEqual(script.read_bytes(), (ROOT / "container/window_overlays.py").read_bytes())
                path = "/installers/" + script.name
                engine.assert_any_call("exec", launcher.NAME, "python3", "-I", path, mode, stdout=subprocess.DEVNULL)
                if mode == "enable":
                    engine.assert_called_with("exec", "--detach", launcher.NAME, "python3", "-I", path, "watch",
                                              stdout=subprocess.DEVNULL)
                else:
                    self.assertEqual(engine.call_count, 1)

    def test_launch_only_runs_overlay_helper_for_opted_in_profile(self):
        marker = launcher.state_root() / "home/.local/state/cad-capsule/fusion-window-overlays"
        with patch.object(launcher, "up", return_value=self.force_target()), patch.object(launcher, "engine"), \
                patch.object(launcher, "supervise", return_value=None), \
                patch.object(launcher, "session_helper") as helper:
            launcher.execute("capsule-runtime", "launch")
            marker.parent.mkdir(parents=True)
            marker.touch()
            launcher.execute("capsule-runtime", "status")
            helper.assert_not_called()
            launcher.execute("capsule-runtime", "launch")
            helper.assert_called_once_with("overlays", "watch")

    def test_cleanup_enable_attaches_to_existing_session_without_launching_fusion(self):
        with patch.object(launcher, "up"), patch.object(launcher, "engine") as engine, \
                patch.object(launcher.shutil, "which", return_value="/fixture/podman"), \
                patch.object(sys, "argv", ["capsule", "wine-cleanup", "enable"]):
            self.assertEqual(launcher.main(), 0)
        script, = (launcher.state_root() / "installers").glob("*.py")
        self.assertEqual(script.read_bytes(), (ROOT / "container/wine_cleanup.py").read_bytes())
        path = "/installers/" + script.name
        self.assertEqual([c.args for c in engine.call_args_list], [
            ("exec", launcher.NAME, "python3", "-I", path, "enable"),
            ("exec", "--detach", launcher.NAME, "python3", "-I", path, "watch")])
        with patch.object(launcher, "up"), patch.object(launcher, "session_helper") as helper:
            launcher.wine_cleanup("disable")
            helper.assert_called_once_with("cleanup", "disable")

    def test_cleanup_status_does_not_start_a_stopped_container(self):
        with patch.object(launcher, "inspect", return_value=None), patch.object(launcher, "up") as up, \
                patch.object(launcher, "engine") as engine, patch("builtins.print") as output:
            launcher.wine_cleanup("status")
            output.assert_called_once_with("Wine cleanup disabled. Container stopped.")
            up.assert_not_called()
            engine.assert_not_called()

    def test_cleanup_launch_gate_preserves_arguments_and_allows_callback(self):
        marker = launcher.prepare_state() / "home/.local/state/cad-capsule/wine-cleanup"
        marker.parent.mkdir(parents=True)
        marker.touch()
        guard = ("flock", "--shared", "--close", "/run/user/1000/wine-activity.lock")
        with patch.object(launcher, "up", return_value=self.force_target()), patch.object(launcher, "engine") as engine, \
                patch.object(launcher, "supervise", return_value=None) as supervise, \
                patch.object(launcher, "session_helper") as helper, \
                patch.object(launcher, "inspect", return_value=self.container(True)):
            launcher.execute("capsule-runtime", "launch", "--ui-scale", "2")
            helper.assert_called_once_with("cleanup", "watch")
            supervise.assert_called_once_with(self.force_target(), ("--ui-scale", "2"))
            launcher.execute("capsule-runtime", "install", "/installers/test.exe")
            engine.assert_called_with("exec", launcher.NAME, *guard, "capsule-runtime", "install", "/installers/test.exe")
            uri = "adskidmgr:/login?code=EXAMPLE&state=a%26b%3D1;$(example)"
            launcher.host_callback(uri)
            engine.assert_called_with("exec", launcher.NAME, *guard, "capsule-runtime", "callback", uri, capture_output=True)
            helper.assert_called_once()

    def test_duplicate_launch_never_enters_up_or_blocks_the_callback(self):
        import fcntl
        lock = launcher.prepare_state() / "startup.lock"
        with lock.open("a") as other, patch.object(launcher, "up") as up, \
                patch.object(launcher, "inspect", return_value=self.force_target()), \
                patch.object(launcher, "engine") as engine, patch.object(launcher.shutil, "which", return_value=None):
            fcntl.flock(other, fcntl.LOCK_EX)
            launcher.launch(())
            up.assert_not_called()
            launcher.host_callback("adskidmgr:/login?code=EXAMPLE")
            self.assertEqual(engine.call_args.args[-2], "callback")
            self.assertIn("in-progress", (launcher.state_root() / "startup.log").read_text())

    def test_startup_pins_container_keeps_arguments_and_omits_sensitive_output(self):
        current = self.force_target()
        with patch.object(launcher, "up", return_value=current), patch.object(launcher.subprocess, "Popen") as popen, \
                patch.object(launcher.shutil, "which", return_value=None):
            result = popen.return_value.__enter__.return_value
            result.returncode = 0
            result.stdout = iter(["starting\n", "identity-dispatched\n", "private URL and document title\n",
                                  "initialized\n", "ready\n"])
            launcher.launch(("--ui-scale", "2"))
            command = popen.call_args.args[0]
            self.assertEqual(command[:5], ["podman", "exec", current["Id"], "python3", "-I"])
            self.assertEqual(command[-3:], ["launch", "--ui-scale", "2"])
            for name, path in zip(("startup", "wine_cleanup"), command[5:7]):
                staged = launcher.state_root() / "installers" / Path(path).name
                self.assertEqual(staged.read_bytes(), (ROOT / "container" / (name + ".py")).read_bytes())
            log = launcher.state_root() / "startup.log"
            self.assertEqual(log.stat().st_mode & 0o777, 0o600)
            self.assertEqual([l.split()[1] for l in log.read_text().splitlines()],
                             ["requested", "starting", "identity-dispatched", "initialized", "ready"])

    def test_stalled_restart_rechecks_identity_and_window_after_consent(self):
        current = self.force_target()
        same = current, ("same",)
        replacement = current, ("different",)
        for answer, response, after, expected in [
                (1, "still-stalled", same, False), (5, "still-stalled", same, False),
                (0, "", same, False), (0, "still-stalled", replacement, False),
                (0, "still-stalled", same, True)]:
            with self.subTest(answer=answer, response=response, after=after), \
                    patch.object(launcher, "quit_target", side_effect=[same, after]), \
                    patch.object(launcher.shutil, "which", return_value="/fixture/zenity"), \
                    patch.object(launcher.subprocess, "run", return_value=subprocess.CompletedProcess([], answer)) as ui, \
                    patch.object(launcher, "engine", return_value=subprocess.CompletedProcess([], 0, stdout=response)) as probe, \
                    patch.object(launcher, "remove_session") as remove:
                self.assertIs(launcher.confirm_restart(current, ("exec", "fixture")), expected)
                self.assertIn("--default-cancel", ui.call_args.args[0])
                self.assertEqual(probe.called, answer == 0)
                if expected:
                    remove.assert_called_once_with(current, 3)
                else:
                    remove.assert_not_called()

    def test_only_one_confirmed_restart_and_no_automatic_repeat_of_prompt(self):
        with patch.object(launcher, "up", return_value=self.force_target()) as up, \
                patch.object(launcher, "supervise", return_value=("recheck",)) as launch, \
                patch.object(launcher, "confirm_restart", return_value=True) as consent, \
                patch.object(launcher.shutil, "which", return_value=None):
            with self.assertRaises(launcher.StartupError):
                launcher.launch(("--ui-scale", "2"))
            self.assertEqual(up.call_count, 2)
            self.assertEqual(launch.call_args_list[0], launch.call_args_list[1])
            consent.assert_called_once()

    def test_changed_staged_overlay_helper_is_never_run(self):
        with patch.object(launcher, "engine") as engine:
            name = launcher.stage_input(ROOT / "container/window_overlays.py", ".py")
            (launcher.state_root() / "installers" / Path(name).name).write_text("changed")
            with self.assertRaisesRegex(ValueError, "differs"):
                launcher.session_helper("overlays", "watch")
            engine.assert_not_called()

    def test_staging_rejects_dangling_link_before_writing_helper(self):
        source = ROOT / "container/window_overlays.py"
        name = launcher.hashlib.sha256(source.read_bytes()).hexdigest() + ".py"
        destination = launcher.prepare_state() / "installers" / name
        target = self.root / "unrelated"
        destination.symlink_to(target)
        with patch.object(launcher, "engine") as engine, self.assertRaisesRegex(ValueError, "regular file"):
            launcher.session_helper("overlays", "watch")
        engine.assert_not_called()
        self.assertTrue(destination.is_symlink())
        self.assertFalse(target.exists())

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

    @staticmethod
    def container(running, identifier="a" * 64, managed=True):
        return {"Name": launcher.NAME, "Id": identifier, "State": {"Running": running},
                "Config": {"Labels": {"io.cad-capsule.managed": "true"} if managed else {}}}

    def test_up_shares_display_gpu_and_private_state_without_host_bus_or_home(self):
        root = launcher.prepare_state()
        with patch.object(launcher, "inspect", side_effect=[None, self.container(True)]), patch.object(launcher, "xauthority", return_value=root / "display.cookie"), patch.object(launcher, "engine") as engine, patch.object(launcher.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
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

    def test_gpu_check_precedes_creation_and_skips_reused_sessions(self):
        root = launcher.prepare_state()
        running = self.container(True)
        order = []
        with patch.object(launcher, "inspect", side_effect=[None, running, running]), \
                patch.object(launcher, "xauthority", return_value=root / "cookie"), \
                patch.object(launcher, "refresh_private_cdi", side_effect=order.append), \
                patch.object(launcher, "engine", side_effect=lambda cmd, *a, **kw: order.append(cmd)), \
                patch.object(launcher.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
            launcher.up()
            launcher.up()
        self.assertEqual(order, [root, "run"])

    def test_cdi_failure_is_reported_before_fusion_monitor_starts(self):
        failure = subprocess.CalledProcessError(125, ["podman", "run"],
            stderr='Error: setting up CDI devices: failed to stat CDI host device "/dev/dri/card1"')
        with patch.object(launcher, "inspect", return_value=None), \
                patch.object(launcher, "xauthority", return_value=self.root / "cookie"), \
                patch.object(launcher, "refresh_private_cdi"), \
                patch.object(launcher, "engine", side_effect=failure), \
                patch.object(launcher, "supervise") as monitor, \
                patch.object(launcher.shutil, "which", return_value=None), patch("builtins.print"):
            with self.assertRaisesRegex(launcher.StartupError, "NVIDIA GPU"):
                launcher.launch(())
            monitor.assert_not_called()
        events = (launcher.state_root() / "startup.log").read_text().splitlines()
        self.assertEqual([line.split()[1] for line in events], ["requested", "gpu-setup-failed"])

    def test_transient_inspect_failure_recovers_stopped_container_before_creation(self):
        old, new = self.container(False), self.container(True, identifier="b" * 64)
        results = [subprocess.CompletedProcess([], 125), subprocess.CompletedProcess([], 0),
                   subprocess.CompletedProcess([], 0, stdout=json.dumps([old])),
                   subprocess.CompletedProcess([], 0, stdout=json.dumps([new])),
                   subprocess.CompletedProcess([], 0)]
        with patch.object(launcher.subprocess, "run", side_effect=results) as podman, patch.object(launcher.time, "sleep"), patch.object(launcher, "xauthority", return_value=self.root / "cookie"), patch.object(launcher, "engine") as engine:
            launcher.up()
        self.assertEqual(podman.call_args_list[1].args[0],
                         ["podman", "container", "exists", "--external", launcher.NAME])
        self.assertEqual(engine.call_args_list[0].args, ("rm", old["Id"]))
        self.assertEqual(engine.call_args_list[1].args[0], "run")
        self.assertEqual(podman.call_args.args[0][:3], ["podman", "exec", new["Id"]])

    def test_storage_error_is_not_treated_as_absent(self):
        with patch.object(launcher.subprocess, "run", return_value=subprocess.CompletedProcess([], 125)), patch.object(launcher.time, "sleep"), patch.object(launcher, "engine") as engine:
            with self.assertRaisesRegex(ValueError, "Podman could not inspect"):
                launcher.up()
        engine.assert_not_called()

    def test_late_name_collision_retries_and_preserves_persistent_projects(self):
        root = launcher.prepare_state()
        project = root / "projects" / "original-fixture.txt"
        project.write_text("saved data")
        stale_runtime = launcher.runtime_directory(root)
        old = dict(self.container(False), Mounts=[{"Destination": "/run/user/1000", "Source": str(stale_runtime)}])
        new = self.container(True, identifier="b" * 64)
        error = subprocess.CalledProcessError(125, ["podman", "run"],
            stderr=f'Error: creating container storage: the container name "{launcher.NAME}" is already in use')
        results = [subprocess.CompletedProcess([], 125), subprocess.CompletedProcess([], 1),
                   subprocess.CompletedProcess([], 0, stdout=json.dumps([old])),
                   subprocess.CompletedProcess([], 0, stdout=json.dumps([new])),
                   subprocess.CompletedProcess([], 0)]
        with patch.object(launcher.subprocess, "run", side_effect=results), patch.object(launcher, "xauthority", return_value=root / "display.cookie"), patch.object(launcher, "engine", side_effect=[error, None, None]) as engine:
            launcher.up()
        self.assertEqual([call.args[0] for call in engine.call_args_list], ["run", "rm", "run"])
        self.assertEqual(engine.call_args_list[1].args, ("rm", old["Id"]))
        self.assertEqual(project.read_text(), "saved data")
        self.assertFalse(stale_runtime.exists())
        self.assertEqual(len(list((root / "runtime").iterdir())), 1)

    def test_unrelated_name_collision_does_not_remove_the_other_container(self):
        error = subprocess.CalledProcessError(125, ["podman", "run"],
            stderr=f'the container name "{launcher.NAME}" is already in use')
        foreign = self.container(False, managed=False)
        results = [subprocess.CompletedProcess([], 125), subprocess.CompletedProcess([], 1),
                   subprocess.CompletedProcess([], 0, stdout=json.dumps([foreign]))]
        with patch.object(launcher.subprocess, "run", side_effect=results), patch.object(launcher, "xauthority", return_value=self.root / "cookie"), patch.object(launcher, "engine", side_effect=error) as engine:
            with self.assertRaisesRegex(ValueError, "belongs to another project"):
                launcher.up()
        engine.assert_called_once()
        self.assertEqual(engine.call_args.args[0], "run")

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
        current = dict(self.container(False), Mounts=[
            {"Destination": "/run/user/1000", "Source": str(own)},
            {"Destination": "/projects", "Source": str(unrelated)},
        ])
        with patch.object(launcher, "inspect", return_value=current), patch.object(launcher, "engine"), patch("builtins.print"):
            launcher.stop()
        self.assertFalse(own.exists())
        self.assertTrue(unrelated.exists())

    def test_does_not_remove_an_unrelated_container_with_the_same_name(self):
        result = subprocess.CompletedProcess([], 0, stdout=json.dumps([self.container(False, managed=False)]))
        with patch.object(launcher.subprocess, "run", return_value=result), patch.object(launcher, "engine") as engine:
            with self.assertRaises(ValueError):
                launcher.stop()
        engine.assert_not_called()

    def force_target(self, identifier="a" * 64):
        return dict(self.container(True, identifier), Mounts=[
            {"Source": str(launcher.state_root() / "home"), "Destination": "/home/capsule"}])

    def test_force_quit_rechecks_session_and_stops_only_after_explicit_confirmation(self):
        current = self.force_target()
        server = subprocess.CompletedProcess([], 0, stdout="HPID COMMAND\n100 wineserver\n")
        with patch.object(launcher, "inspect", return_value=current), \
                patch.object(launcher.shutil, "which", return_value="/fixture/zenity"), \
                patch.object(launcher.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as ui, \
                patch.object(launcher, "engine", return_value=server) as engine, \
                patch.object(launcher, "cleanup_runtime") as cleanup, patch.object(launcher, "up") as up:
            launcher.force_quit()
            self.assertIn("--default-cancel", ui.call_args.args[0])
            self.assertEqual([call.args[0] for call in engine.call_args_list], ["top", "top", "stop", "rm"])
            engine.assert_any_call("stop", "--time=3", current["Id"])
            engine.assert_called_with("rm", current["Id"])
            cleanup.assert_called_once_with(current)
            up.assert_not_called()

    def test_force_quit_cancel_timeout_or_dialog_failure_never_stops(self):
        with patch.object(launcher, "inspect", return_value=self.force_target()), \
                patch.object(launcher.shutil, "which", return_value="/fixture/zenity"), \
                patch.object(launcher.subprocess, "run") as ui, \
                patch.object(launcher, "engine", return_value=subprocess.CompletedProcess([], 0, stdout="")) as engine:
            for code in (1, 5, -1):
                ui.return_value.returncode = code
                launcher.force_quit()
            self.assertEqual([c.args[0] for c in engine.call_args_list], ["top"] * 3)

    def test_force_quit_refuses_replacement_session_or_foreign_home(self):
        current = self.force_target()
        other = self.force_target("b" * 64)
        foreign = dict(current, Mounts=[{"Source": "/elsewhere", "Destination": "/home/capsule"}])
        for refreshed, pid in ((other, 31), (current, 32), (foreign, 31)):
            with self.subTest(pid=pid), patch.object(launcher, "inspect", side_effect=[current, refreshed]), \
                    patch.object(launcher.shutil, "which", return_value="/fixture/zenity"), \
                    patch.object(launcher.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)), \
                    patch.object(launcher, "engine", side_effect=[
                        subprocess.CompletedProcess([], 0, stdout=f"{p} wineserver\n") for p in (31, pid)]) as engine:
                with self.assertRaises(ValueError):
                    launcher.force_quit()
                self.assertTrue(all(c.args[0] == "top" for c in engine.call_args_list))

    def test_force_quit_rejects_rapid_relaunch_on_the_same_wine_server(self):
        proc = self.root / "proc"
        app = proc / "45"
        app.mkdir(parents=True)
        (app / "cmdline").write_bytes(b"C:\\fixture\\Fusion360.exe\0private-argument\0")
        listing = "HPID COMMAND\n31 wineserver\n45 CrBrowserMain\n"
        stat = app / "stat"
        stat.write_text("45 (CrBrowserMain) S " + "0 " * 18 + "123")
        first = launcher.quit_processes(listing, proc)
        self.assertEqual(first[1], {("45", b"123")})
        self.assertEqual(first, launcher.quit_processes(listing.replace("CrBrowserMain", "worker"), proc))
        stat.write_text("45 (worker) S " + "0 " * 18 + "456")
        replacement = launcher.quit_processes(listing, proc)
        self.assertEqual(first[0], replacement[0])
        self.assertNotEqual(first[1], replacement[1])
        with patch.object(launcher, "inspect", return_value=self.force_target()), \
                patch.object(launcher.shutil, "which", return_value="/fixture/zenity"), \
                patch.object(launcher.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)), \
                patch.object(launcher, "engine"), \
                patch.object(launcher, "quit_processes", side_effect=[first, replacement]), \
                patch.object(launcher, "remove_session") as remove:
            with self.assertRaisesRegex(ValueError, "session changed"):
                launcher.force_quit()
            remove.assert_not_called()

    def test_force_quit_of_stopped_container_never_launches_it(self):
        with patch.object(launcher, "inspect", return_value=self.container(False)), \
                patch.object(launcher.shutil, "which", return_value="/fixture/zenity"), \
                patch.object(launcher.subprocess, "run") as ui, patch.object(launcher, "engine") as engine, \
                patch.object(launcher, "up") as up:
            launcher.force_quit()
            self.assertIn("--info", ui.call_args.args[0])
            engine.assert_not_called()
            up.assert_not_called()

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

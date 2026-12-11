# SPDX-License-Identifier: MIT
"""Original filesystem/process fixtures for Fusion's scripting environment owner."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("scripting", Path(__file__).resolve().parents[1] / "container/scripting.py")
scripting = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scripting)
INFO = {"version": "3.14.7", "implementation": "cpython", "bits": 64,
        "platform": "win32", "extension_suffix": ".cp314-win_amd64.pyd"}


class ScriptingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.prefix, self.home, self.projects, self.proc = [self.root / name for name in ("prefix", "home", "projects", "proc")]
        self.proc.mkdir()
        self.owner = scripting.Scripting(self.prefix, self.home, self.projects, self.proc)
        self.first = self.product("first")
        self.calls = []

    def product(self, name):
        path = self.prefix / "drive_c/users/capsule/AppData/Local/Autodesk/webdeploy/production" / name
        (path / "Python").mkdir(parents=True)
        (path / "Fusion360.exe").write_text("Original fixture, not an executable")
        (path / "Python/python.exe").write_text("Original fixture, not an executable")
        return path

    def active(self, deployment, prefix=None):
        process = self.proc / str(100 + len(list(self.proc.iterdir())))
        process.mkdir()
        argument = "C:/" + str((deployment / "Fusion360.exe").relative_to(self.prefix / "drive_c"))
        (process / "cmdline").write_bytes(argument.replace("/", "\\").encode() + b"\0")
        (process / "environ").write_bytes(os.fsencode("WINEPREFIX=" + str(prefix or self.prefix)) + b"\0")

    def report(self, sha="a" * 64):
        return {"version": "1", "install": [{"metadata": {"name": "capsule-fixture", "version": "1.0"},
                "download_info": {"url": "file:///Z:/wheelhouse/capsule_fixture-1.0-py3-none-any.whl",
                                  "archive_info": {"hashes": {"sha256": sha}}}}]}

    @staticmethod
    def unix(value):
        return Path(value[2:].replace("\\", "/"))

    def fake_python(self, program, arguments, **kwargs):
        self.calls.append((program, arguments, kwargs))
        if "install" in arguments:
            target = self.unix(arguments[arguments.index("--target") + 1])
            (target / "capsule_fixture.py").write_text("ANSWER = 42\n")
            report = self.unix(arguments[arguments.index("--report") + 1])
            report.write_text(json.dumps(self.report()))
        return json.dumps(INFO)

    def install_fixture(self):
        self.owner.new(self.first, "Example")
        with patch.object(self.owner, "setup", return_value=self.root / "tool.exe"), patch.object(self.owner, "python", side_effect=self.fake_python):
            return self.owner.install(self.first, INFO, "Example")

    def test_running_deployment_wins_and_other_prefix_is_ignored(self):
        second = self.product("second")
        self.active(second, self.root / "someone-elses-prefix")
        with self.assertRaises(ValueError):
            self.owner.deployment()
        self.active(self.first)
        self.assertEqual(self.owner.deployment(), self.first)
        with self.assertRaises(ValueError):
            self.owner.deployment(second)

    def test_offline_multiple_versions_and_multiple_active_versions_need_selection(self):
        second = self.product("second")
        with self.assertRaises(ValueError):
            self.owner.deployment()
        self.assertEqual(self.owner.deployment(second), second)
        self.active(self.first)
        self.active(second)
        with self.assertRaises(ValueError):
            self.owner.deployment()

    def test_scaffold_is_discoverable_idempotent_and_preserves_edits(self):
        first = self.owner.new(self.first, "Example")
        folder, link = Path(first["script"]), Path(first["discovery_link"])
        self.assertEqual(link.resolve(), folder)
        manifest = json.loads((folder / "Example.manifest").read_text())
        self.assertEqual(manifest["type"], "script")
        compile((folder / "Example.py").read_text(), "Example.py", "exec")
        (folder / "Example.py").write_text("# keep my changes\n")
        self.assertEqual(self.owner.new(self.first, "Example"), first)
        self.assertEqual((folder / "Example.py").read_text(), "# keep my changes\n")

    def test_scaffold_refuses_unrelated_data_and_path_escape(self):
        for name in ("../escape", "CON", "for", "a-b", "9name"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.owner.new(self.first, name)
        folder = self.projects / "scripts/Other"
        folder.mkdir(parents=True)
        (folder / "personal.py").write_text("# preserve\n")
        with self.assertRaises(ValueError):
            self.owner.new(self.first, "Other")
        (folder.parent / "Escape").symlink_to(self.root / "outside")
        with self.assertRaises(ValueError):
            self.owner.new(self.first, "Escape")
        self.assertEqual((folder / "personal.py").read_text(), "# preserve\n")

    def test_scaffold_refuses_an_existing_unrelated_discovery_entry(self):
        scripts = self.prefix / "drive_c/users/capsule/AppData/Roaming/Autodesk/Autodesk Fusion 360/API/Scripts"
        (scripts / "Example").mkdir(parents=True)
        with self.assertRaises(ValueError):
            self.owner.new(self.first, "Example")
        self.assertFalse((self.projects / "scripts/Example").exists())

    def test_windows_case_collisions_do_not_create_shadow_scripts(self):
        self.owner.new(self.first, "Example")
        with self.assertRaises(ValueError):
            self.owner.new(self.first, "example")
        self.assertFalse((self.projects / "scripts/example").exists())

    def test_tooling_cannot_be_redirected_into_the_vendor_prefix(self):
        self.owner.tools.parent.mkdir(parents=True)
        self.owner.tools.symlink_to(self.first, target_is_directory=True)
        with self.assertRaises(ValueError):
            scripting.Scripting(self.prefix, self.home, self.projects, self.proc)

    def test_setup_bootstraps_pip_only_in_owned_venv_and_reuses_it(self):
        original = (self.first / "Python/python.exe").read_bytes()
        with patch.object(self.owner, "python", side_effect=self.fake_python):
            first = self.owner.setup(self.first, INFO)
            self.assertEqual(self.owner.setup(self.first, INFO), first)
        bootstraps = [row for row in self.calls if "ensurepip" in row[1]]
        self.assertEqual(len(bootstraps), 1)
        self.assertEqual(bootstraps[0][0], first)
        self.assertTrue(first.is_relative_to(self.owner.tools))
        self.assertFalse(first.is_relative_to(self.first))
        self.assertEqual((self.first / "Python/python.exe").read_bytes(), original)

    def test_setup_refuses_unrecognized_existing_tool_directory(self):
        folder, _identity = self.owner.environment(self.first, INFO)
        folder.mkdir(parents=True)
        with self.assertRaises(ValueError):
            self.owner.setup(self.first, INFO)

    def test_install_locks_wheels_and_replays_with_hash_verification(self):
        self.assertFalse(self.install_fixture()["replayed_lock"])
        folder = self.owner.script("Example")
        self.assertIn("capsule-fixture==1.0 --hash=sha256:", (folder / "requirements.lock").read_text())
        with patch.object(self.owner, "setup", return_value=self.root / "tool.exe"), patch.object(self.owner, "python", side_effect=self.fake_python):
            self.assertTrue(self.owner.install(self.first, INFO, "Example")["replayed_lock"])
        command = [args for _program, args, _kwargs in self.calls if "install" in args][-1]
        self.assertIn("--require-hashes", command)
        self.assertIn("--only-binary=:all:", command)
        self.assertEqual((folder / "capsule_fixture.py").exists(), False)
        self.assertTrue((folder / "_vendor/capsule_fixture.py").is_file())

    def test_changed_inputs_or_python_require_explicit_refresh(self):
        self.install_fixture()
        folder = self.owner.script("Example")
        (folder / "requirements.txt").write_text("capsule-fixture==1.0\n")
        with self.assertRaises(ValueError):
            self.owner.install(self.first, INFO, "Example")
        with self.assertRaises(ValueError):
            self.owner.install(self.first, dict(INFO, version="3.15.0"), "Example")
        with patch.object(self.owner, "setup", return_value=self.root / "tool.exe"), patch.object(self.owner, "python", side_effect=self.fake_python):
            self.assertFalse(self.owner.install(self.first, INFO, "Example", refresh=True)["replayed_lock"])

    def test_failed_install_preserves_old_dependencies_lock_and_script(self):
        self.install_fixture()
        folder = self.owner.script("Example")
        before = {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
        with patch.object(self.owner, "setup", return_value=self.root / "tool.exe"), patch.object(self.owner, "python", side_effect=ValueError("original fixture failure")):
            with self.assertRaises(ValueError):
                self.owner.install(self.first, INFO, "Example", refresh=True)
        self.assertEqual({str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}, before)

    def test_activation_write_failure_restores_previous_ready_state(self):
        self.install_fixture()
        folder = self.owner.script("Example")
        before = {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
        original = scripting.atomic_text

        def fail_metadata(path, value):
            if path.name == scripting.SCRIPT_STATE:
                raise OSError("fixture write failure")
            original(path, value)

        with patch.object(self.owner, "setup", return_value=self.root / "tool.exe"), patch.object(self.owner, "python", side_effect=self.fake_python), patch.object(scripting, "atomic_text", side_effect=fail_metadata):
            with self.assertRaises(OSError):
                self.owner.install(self.first, INFO, "Example", refresh=True)
        self.assertEqual({str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}, before)

    def test_missing_hashes_and_source_archives_cannot_be_locked(self):
        with self.assertRaises(ValueError):
            scripting.lock_text(self.report(""))
        report = self.report()
        report["install"][0]["download_info"]["url"] = "https://example.invalid/fixture.tar.gz"
        with self.assertRaises(ValueError):
            scripting.lock_text(report)

    def test_only_named_requirements_reach_pip(self):
        scripting.validate_requirements('# comment\nrequests[socks]>=2; python_version >= "3.14"\n')
        for value in ('-r other.txt', '-e .', '../source', 'local.tar.gz', 'name @ https://example.invalid/source.zip', 'name --index-url https://example.invalid'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                scripting.validate_requirements(value)

    def test_check_rejects_stale_environment_before_importing_anything(self):
        self.install_fixture()
        environment, identity = self.owner.environment(self.first, INFO)
        environment.mkdir(parents=True)
        (environment / ".cad-capsule-tools.json").write_text(json.dumps({"owner": scripting.OWNER, "identity": identity, "ready": True}))
        with patch.object(self.owner, "python", return_value=json.dumps(INFO)) as run:
            with self.assertRaises(ValueError):
                self.owner.check(self.first, dict(INFO, version="3.15.0"), "Example", ["capsule_fixture"])
        run.assert_not_called()

    def test_inherited_python_configuration_is_removed_and_failure_log_is_private(self):
        self.owner.tools.mkdir(parents=True)
        with patch.dict(os.environ, {"PYTHONPATH": "/wrong/python", "PYTHONHOME": "/wrong/home"}), patch.object(scripting.subprocess, "run") as run:
            run.return_value.returncode = 1
            with self.assertRaises(ValueError) as failure:
                self.owner.python(self.first / "Python/python.exe", ["-c", "pass"])
        environment = run.call_args.kwargs["env"]
        self.assertNotIn("PYTHONPATH", environment)
        self.assertNotIn("PYTHONHOME", environment)
        self.assertNotIn("pass", str(failure.exception))
        self.assertEqual((self.owner.tools / "python.log").stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()

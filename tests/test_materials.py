# SPDX-License-Identifier: MIT
"""Original cache/message fixtures; no Fusion process, downloads, or vendor data."""
import contextlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("materials", ROOT / "container/materials.py")
materials = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(materials)


class MaterialTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.prefix = self.root / "prefix"
        self.user = self.prefix / "drive_c/users/original-user"
        deployment = self.user / "AppData/Local/Autodesk/webdeploy/production/original-version"
        deployment.mkdir(parents=True)
        (deployment / "Fusion360.exe").write_text("original fixture")
        self.folder = materials.addin_folder(self.user)
        self.cache_root = self.user / "AppData/Local/Autodesk/Common/Material Library/1.2.3"
        self.cache = materials.Cache(self.cache_root)
        for name in materials.LIBRARIES:
            path = self.cache_root / "slib/content" / name / "infostore.db"
            path.parent.mkdir(parents=True)
            with contextlib.closing(sqlite3.connect(path)) as database, database:
                database.executescript("CREATE TABLE infomaster(materialID TEXT PRIMARY KEY,status INTEGER);"
                                       "CREATE TABLE infodetail(stringvalue TEXT,type TEXT);")
                database.execute("INSERT INTO infomaster VALUES (?,6)", (materials.ASSET_PREFIX + "Original-installed",))
        self.resource = self.cache_root / "slib/resource/cloud/resource/1/original-texture.png"
        self.resource.parent.mkdir(parents=True)
        self.resource.write_text("original nonempty texture fixture")
        self.report = self.root / "materials.json"

    def change(self, query, parameters=()):
        with contextlib.closing(sqlite3.connect(self.cache_root / "slib/content/advancedappearance/infostore.db")) as database, database:
            database.execute(query, parameters)

    def test_cache_preserves_both_native_ready_states_and_checks_actual_texture_files(self):
        self.change("INSERT INTO infomaster VALUES (?,7)", (materials.ASSET_PREFIX + "Original-downloaded",))
        self.change("INSERT INTO infodetail VALUES (?, 'Textures')", ("cloud/resource/original-texture.png",))
        self.assertTrue(self.cache.verify()["complete"])
        self.assertEqual(set(self.cache.assets().values()), {6, 7})
        self.resource.write_text("")
        result = self.cache.verify()
        self.assertFalse(result["complete"])
        self.assertEqual(result["libraries"]["advancedappearance"]["missing_or_empty_textures"], 1)

    def test_reduced_or_missing_catalog_records_are_incomplete(self):
        self.change("UPDATE infomaster SET status=22")
        self.assertFalse(self.cache.verify()["complete"])
        self.change("DELETE FROM infomaster")
        with self.assertRaises(ValueError):
            self.cache.assets()
        self.assertFalse(self.cache.verify()["complete"])

    def test_only_single_short_asset_ids_are_accepted(self):
        for value in ("cloud/resource/Original", "Original-1 Original-2", "Original\ncommand", "https://example.invalid", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                materials.asset_name(value)
        self.change("INSERT INTO infomaster VALUES ('unknown/catalog/Original',2)")
        with self.assertRaises(ValueError):
            self.cache.assets()

    def test_profile_and_cache_discovery_refuse_ambiguity(self):
        self.assertEqual(materials.profile(self.prefix), self.user)
        self.assertEqual(materials.cache_for(self.user).root, self.cache_root)
        other = self.cache_root.parent / "2.0/slib/content/advancedappearance/infostore.db"
        other.parent.mkdir(parents=True)
        other.write_text("original older catalog fixture")
        with self.assertRaises(ValueError):
            materials.cache_for(self.user)

    def test_prepare_and_disable_preserve_unrelated_files_and_reject_foreign_helpers(self):
        materials.prepare(self.folder)
        sentinel = self.folder / "original-diagnostic.json"
        sentinel.write_text("original preserved fixture")
        manifest = self.folder / (materials.ADDIN_NAME + ".manifest")
        self.assertTrue(json.loads(manifest.read_text())["runOnStartup"])
        with patch.object(materials, "exchange", side_effect=ValueError("not running")):
            materials.disable(self.folder)
        self.assertFalse(json.loads(manifest.read_text())["runOnStartup"])
        self.assertEqual(sentinel.read_text(), "original preserved fixture")
        manifest.write_text('{"id":"unrelated-original-fixture"}')
        with self.assertRaises(ValueError):
            materials.addin_folder(self.user)

    def test_redirected_helper_files_are_rejected_before_writes(self):
        materials.prepare(self.folder)
        target = self.root / "unrelated-file"
        target.write_text("preserve me")
        (self.folder / "request.json").symlink_to(target)
        with self.assertRaises(ValueError):
            materials.addin_folder(self.user)
        self.assertEqual(target.read_text(), "preserve me")

    def test_exchange_ignores_stale_nonce_and_never_reads_partial_json(self):
        materials.prepare(self.folder)
        materials.atomic_json(self.folder / "result.json", {"id": "stale", "success": True})
        calls = []

        def answer(_):
            request = json.loads((self.folder / "request.json").read_text())
            calls.append(request)
            materials.atomic_json(self.folder / "result.json", {"id": request["id"], "success": True})

        with patch.object(materials.time, "sleep", side_effect=answer):
            self.assertTrue(materials.exchange(self.folder, "ping")["success"])
        self.assertEqual(len(calls), 1)
        self.assertFalse(any(self.folder.glob(".materials-*")))

    def test_resume_skips_installed_assets_and_verifies_before_completion(self):
        materials.prepare(self.folder)
        self.change("INSERT INTO infomaster VALUES (?,22)", (materials.ASSET_PREFIX + "Original-pending",))
        requests = []

        def native(folder, action, asset=None):
            requests.append((action, asset))
            if action == "download":
                self.change("UPDATE infomaster SET status=7 WHERE materialID=?", (materials.ASSET_PREFIX + asset,))
            return {"success": True}

        with patch.object(materials, "exchange", side_effect=native), patch.object(materials, "disable") as disable:
            result = materials.download(self.folder, self.cache, self.report, 60)
        self.assertEqual(requests, [("ping", None), ("download", "Original-pending")])
        self.assertEqual(result["queued"], 1)
        self.assertEqual(result["state"], "complete")
        self.assertTrue(result["verification"]["complete"])
        disable.assert_called_once_with(self.folder)

    def test_acknowledgement_without_native_completion_does_not_succeed(self):
        materials.prepare(self.folder)
        self.change("UPDATE infomaster SET status=2")
        with patch.object(materials, "exchange", return_value={"success": True}), patch.object(materials, "disable") as disable, patch.object(materials.time, "monotonic", side_effect=[0, 1, 100]), self.assertRaises(ValueError):
            materials.download(self.folder, self.cache, self.report, 60)
        self.assertEqual(json.loads(self.report.read_text())["state"], "interrupted")
        self.assertEqual(set(self.cache.assets().values()), {2})
        disable.assert_called_once_with(self.folder)

    def test_failure_preserves_cache_and_stops_helper(self):
        materials.prepare(self.folder)
        self.change("UPDATE infomaster SET status=2")
        with patch.object(materials, "exchange", side_effect=[{"success": True}, ValueError("original failed request")]), patch.object(materials, "disable") as disable, self.assertRaises(ValueError):
            materials.download(self.folder, self.cache, self.report, 60)
        self.assertEqual(json.loads(self.report.read_text())["state"], "interrupted")
        self.assertEqual(set(self.cache.assets().values()), {2})
        disable.assert_called_once_with(self.folder)

    def test_native_addin_limits_commands_and_detaches_its_event(self):
        materials.prepare(self.folder)
        event = Mock()
        app = Mock(isStartupComplete=True)
        app.registerCustomEvent.return_value = event
        app.executeTextCommand.side_effect = lambda command: "start downloading " + command.split()[-1]
        core = types.ModuleType("adsk.core")
        core.CustomEventHandler = object
        core.Application = types.SimpleNamespace(get=lambda: app)
        adsk = types.ModuleType("adsk")
        adsk.core = core
        with patch.dict(sys.modules, {"adsk": adsk, "adsk.core": core}), patch.object(materials, "__file__", str(self.folder / "CadCapsuleMaterials.py")), patch.object(materials.threading, "Thread"):
            self.addCleanup(materials.stop, None)
            materials.run(None)
            handler = materials.SESSION["handler"]
            handler.notify(types.SimpleNamespace(additionalInfo=json.dumps({"id": "fixture", "action": "download", "asset": "Original-001"})))
            self.assertTrue(json.loads((self.folder / "result.json").read_text())["success"])
            app.executeTextCommand.assert_called_once_with("Materials.DownloadMaterial Original-001")
            handler.notify(types.SimpleNamespace(additionalInfo=json.dumps({"id": "fixture", "action": "download", "asset": "Original-001\nNewDocument"})))
            self.assertFalse(json.loads((self.folder / "result.json").read_text())["success"])
            self.assertEqual(app.executeTextCommand.call_count, 1)
            handler.notify(types.SimpleNamespace(additionalInfo=json.dumps({"id": "fixture", "action": "stop"})))
            self.assertIsNone(materials.SESSION)
            event.remove.assert_called_once_with(handler)
            app.unregisterCustomEvent.assert_called_once_with(materials.EVENT_ID)
            self.assertFalse(json.loads((self.folder / "CadCapsuleMaterials.manifest").read_text())["runOnStartup"])


if __name__ == "__main__":
    unittest.main()

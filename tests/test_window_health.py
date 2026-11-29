# SPDX-License-Identifier: MIT
import importlib.util
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import Mock

SPEC = importlib.util.spec_from_file_location('window_health', Path(__file__).resolve().parents[1] / 'container/window_health.py')
health = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(health)


class WindowHealthTests(unittest.TestCase):
    def test_process_identity_requires_fusion_and_the_exact_private_prefix(self):
        with tempfile.TemporaryDirectory() as root:
            proc = Path(root)
            process = proc / '42'
            process.mkdir()
            (process / 'cmdline').write_bytes(b'C:\\installed\\Fusion360.exe\0')
            (process / 'environ').write_bytes(b'WINEPREFIX=/private/prefix\0')
            self.assertTrue(health.owned_process(42, Path('/private/prefix'), proc))
            self.assertFalse(health.owned_process(42, Path('/other/prefix'), proc))
            (process / 'cmdline').write_bytes(b'/usr/bin/firefox\0')
            self.assertFalse(health.owned_process(42, Path('/private/prefix'), proc))
            self.assertFalse(health.owned_process(99, Path('/private/prefix'), proc))

    def test_wildcard_auth_still_requires_the_display_and_allowed_mechanism(self):
        entries = [(65535, b'host', b'0', b'MIT-MAGIC-COOKIE-1', b'original-test-fixture')]
        kinds = (b'MIT-MAGIC-COOKIE-1',)
        self.assertEqual(health.wildcard_auth(entries, 0, kinds), (kinds[0], b'original-test-fixture'))
        self.assertIsNone(health.wildcard_auth(entries, 1, kinds))
        self.assertIsNone(health.wildcard_auth(entries, 0, (b'other-mechanism',)))
        self.assertIsNone(health.wildcard_auth([(256, *entries[0][1:])], 0, kinds))

    def window(self):
        window = Mock(id=12)
        window.get_wm_class.return_value = ('fusion360.exe', 'fusion360.exe')
        window.get_full_property.return_value = types.SimpleNamespace(value=[42])
        window.get_wm_protocols.return_value = [1, 2, 3]
        return window

    def test_only_ping_is_removed_and_restoration_preserves_new_protocols(self):
        window = self.window()
        saved = {}
        health.update_window(window, 2, 99, True, saved, lambda pid: pid == 42)
        window.set_wm_protocols.assert_called_once_with([1, 3])
        window.get_wm_protocols.return_value = [1, 3, 4]
        health.update_window(window, 2, 99, False, saved, lambda pid: pid == 42)
        window.set_wm_protocols.assert_called_with([1, 2, 3, 4])
        self.assertFalse(saved)

    def test_other_windows_and_reused_ids_are_never_changed(self):
        for classes, owns in [(('firefox', 'Firefox'), True), (('fusion360.exe', 'fusion360.exe'), False)]:
            with self.subTest(classes=classes, owns=owns):
                window = self.window()
                window.get_wm_class.return_value = classes
                health.update_window(window, 2, 99, True, {}, lambda pid: owns)
                window.set_wm_protocols.assert_not_called()
        window = self.window()
        saved = {(12, 41): 1}  # The old window ID belonged to a different process.
        health.update_window(window, 2, 99, False, saved, lambda pid: True)
        window.set_wm_protocols.assert_not_called()


if __name__ == '__main__':
    unittest.main()

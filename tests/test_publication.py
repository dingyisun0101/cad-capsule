# SPDX-License-Identifier: MIT
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("publication", ROOT / "tools/check_publication.py")
publication = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publication)


class PublicationTests(unittest.TestCase):
    def test_rejects_installers_profiles_and_unreviewed_files_even_if_forced_into_git(self):
        for name in ("installer.exe", "wineprefix/system.reg", "browser/cookies.sqlite", "docs/private.log", "new_script.py"):
            self.assertIsNotNone(publication.check_content(name, b"example"))

    def test_rejects_binary_content_in_a_source_path(self):
        self.assertIsNotNone(publication.check_content("README.md", b"MZ\0fixture"))

    def test_recognizes_secret_shapes_without_echoing_them(self):
        value = ("gh" + "p_" + "x" * 36).encode()
        reason = publication.check_content("README.md", value)
        self.assertIsNotNone(reason)
        self.assertNotIn(value.decode(), reason)

    def test_original_text_is_allowed(self):
        self.assertIsNone(publication.check_content("README.md", b"Original project documentation.\n"))


if __name__ == "__main__":
    unittest.main()

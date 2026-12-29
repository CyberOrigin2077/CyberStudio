"""Local Objects media must be complete before the player switches away from the release."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import _env
from cyberstudio import physics_media as media


class LocalReplayTests(unittest.TestCase):
    def test_all_takes_point_at_matching_input_data(self):
        catalog, assets = media._files()
        self.assertEqual(catalog["version"], 2)
        self.assertEqual(len(catalog["takes"]), 30)
        self.assertEqual(len(assets), 27)
        for name, info in catalog["takes"].items():
            self.assertGreater(info["frames"], 0, name)
            for kind in ("contact", "motion", "inventory", "liquid"):
                entry = info.get(kind)
                if entry:
                    self.assertEqual(Path(entry["file"]).name, entry["file"])
                    self.assertEqual(entry["bytes"], assets[entry["file"]])
                    self.assertIn("/" + entry["file"], entry["url"])

    def test_partial_download_and_unlisted_content(self):
        handler = Mock()
        with tempfile.TemporaryDirectory() as folder, patch.object(media, "HOME", Path(folder)):
            root = Path(folder) / "physics-media"
            index = media.PREFIX + "replay-v2.json"
            self.assertFalse(media.serve_cached(handler, index))
            target = root / "replay-v2"
            target.mkdir(parents=True)
            (target / "private.bin").write_bytes(b"not an asset")
            self.assertFalse(media.serve_cached(handler, media.PREFIX + "replay-v2/private.bin"))
            self.assertFalse(media.serve_cached(handler, media.PREFIX + "replay-v2/../private.bin"))
            handler._serve_file.assert_not_called()
            with patch.object(media, "_files", return_value=({"version": 2}, {"contact.bin": 3})):
                (target / "contact.bin").write_bytes(b"ab")
                self.assertTrue(media.serve_cached(handler, index))
                handler._send_json.assert_called_with({"version": 2, "local": False, "pourLocal": False})
                (target / "contact.bin").write_bytes(b"abc")
                self.assertTrue(media.serve_cached(handler, index))
                handler._send_json.assert_called_with({"version": 2, "local": True, "pourLocal": False})
                self.assertTrue(media.serve_cached(handler, media.PREFIX + "replay-v2/contact.bin"))
                handler._serve_file.assert_called_once_with(target / "contact.bin", download=False)

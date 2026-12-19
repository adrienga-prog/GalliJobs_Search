"""Tests de l'export et de l'import d'un profil (sans réseau)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import webapp

WEBHOOK = "https://discord.com/api/webhooks/123456789/abcdef"


class ProfileTransferTests(unittest.TestCase):
    """Export/import d'un profil : réglages et webhook Discord."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._saved = {
            "BASE_DIR": config.BASE_DIR,
            "DATA_DIR": config.DATA_DIR,
            "PROFILES_DIR": config.PROFILES_DIR,
            "PROFILE_DIR": config.PROFILE_DIR,
            "SETTINGS_FILE": config.SETTINGS_FILE,
            "DISCORD_WEBHOOK_FILE": config.DISCORD_WEBHOOK_FILE,
        }
        config.BASE_DIR = base
        config.DATA_DIR = base / "data"
        config.PROFILES_DIR = config.DATA_DIR / "profiles"
        config.PROFILE_DIR = config.PROFILES_DIR / "exemple"
        config.SETTINGS_FILE = config.PROFILE_DIR / "settings.json"
        config.DISCORD_WEBHOOK_FILE = config.PROFILE_DIR / "discord_webhook.txt"
        config.PROFILE_DIR.mkdir(parents=True)
        self.settings = {
            "search": {"sites": ["apec"], "search_terms": ["Boulanger"]},
            "filters": {"title_keywords": ["fournil"]},
            "scoring": {"title_scores": {"boulanger": 50}},
            "discord": {"min_score": 30},
            "schedule": {"interval_hours": 12},
        }
        config.SETTINGS_FILE.write_text(
            json.dumps(self.settings, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        config.DISCORD_WEBHOOK_FILE.write_text(WEBHOOK + "\n", encoding="utf-8")

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(config, name, value)
        self._tmp.cleanup()

    def _bundle(self) -> dict:
        bundle = webapp.export_profile("exemple")
        self.assertIsNotNone(bundle)
        assert bundle is not None
        return bundle

    def test_export_contains_settings_and_webhook(self) -> None:
        bundle = self._bundle()

        self.assertEqual(bundle["format"], "gallijobs-profile")
        self.assertEqual(bundle["version"], 1)
        self.assertEqual(bundle["profile"], "exemple")
        self.assertEqual(bundle["settings"], self.settings)
        self.assertEqual(bundle["webhook_url"], WEBHOOK)

    def test_export_unknown_profile_returns_none(self) -> None:
        self.assertIsNone(webapp.export_profile("inconnu"))

    def test_import_creates_a_copy(self) -> None:
        slug, errors = webapp.import_profile(self._bundle())

        self.assertEqual(errors, [])
        self.assertEqual(slug, "exemple-2")
        folder = config.PROFILES_DIR / "exemple-2"
        self.assertEqual(
            json.loads((folder / "settings.json").read_text(encoding="utf-8")),
            self.settings,
        )
        self.assertEqual(
            (folder / "discord_webhook.txt").read_text(encoding="utf-8").strip(),
            WEBHOOK,
        )
        self.assertTrue((config.BASE_DIR / "Collecte_exemple-2.bat").is_file())

    def test_import_rejects_foreign_files(self) -> None:
        for bundle in (
            {},
            {"format": "autre", "version": 1, "settings": {}},
            {"format": "gallijobs-profile", "version": 99, "settings": {}},
            {"format": "gallijobs-profile", "version": 1},
        ):
            slug, errors = webapp.import_profile(bundle)

            self.assertIsNone(slug)
            self.assertTrue(errors)

        self.assertEqual(
            [path.name for path in config.PROFILES_DIR.iterdir()], ["exemple"]
        )

    def test_import_rejects_invalid_webhook(self) -> None:
        bundle = self._bundle()
        bundle["webhook_url"] = "https://example.com/hook"

        slug, errors = webapp.import_profile(bundle)

        self.assertIsNone(slug)
        self.assertIn("webhook", errors[0].lower())

    def test_import_ignores_unknown_blocks(self) -> None:
        bundle = self._bundle()
        bundle["settings"] = {
            "search": {"search_terms": ["Drone"]},
            "inconnu": {"x": 1},
        }

        slug, errors = webapp.import_profile(bundle)

        self.assertEqual(errors, [])
        assert slug is not None
        saved = json.loads(
            (config.PROFILES_DIR / slug / "settings.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(saved, {"search": {"search_terms": ["Drone"]}})

    def test_import_accepts_blank_profile(self) -> None:
        slug, errors = webapp.import_profile(
            {
                "format": "gallijobs-profile",
                "version": 1,
                "profile": "vide",
                "settings": {},
            }
        )

        self.assertEqual(errors, [])
        assert slug is not None
        self.assertEqual(
            json.loads(
                (config.PROFILES_DIR / slug / "settings.json").read_text(
                    encoding="utf-8"
                )
            ),
            {},
        )

    def test_round_trip_keeps_settings(self) -> None:
        slug, errors = webapp.import_profile(self._bundle())
        self.assertEqual(errors, [])
        assert slug is not None

        exported = webapp.export_profile(slug)

        assert exported is not None
        self.assertEqual(exported["settings"], self.settings)
        self.assertEqual(exported["webhook_url"], WEBHOOK)

    def test_import_profiles_accepts_a_group_file(self) -> None:
        """Un fichier d'export groupé crée tous ses profils."""
        first = self._bundle()
        second = self._bundle()
        second["profile"] = "exemple-3"

        created, errors = webapp.import_profiles(
            {
                "format": "gallijobs-profiles",
                "version": 1,
                "profiles": [first, second],
            }
        )

        self.assertEqual(errors, [])
        self.assertEqual(len(created), 2)
        self.assertNotEqual(created[0], created[1])
        names = {path.name for path in config.PROFILES_DIR.iterdir()}
        self.assertTrue(set(created).issubset(names))

    def test_import_profiles_accepts_a_bare_list(self) -> None:
        created, errors = webapp.import_profiles([self._bundle()])

        self.assertEqual(errors, [])
        self.assertEqual(len(created), 1)

    def test_import_profiles_keeps_going_after_a_bad_bundle(self) -> None:
        created, errors = webapp.import_profiles(
            [self._bundle(), {"format": "autre", "version": 1, "settings": {}}]
        )

        self.assertEqual(len(created), 1)
        self.assertTrue(errors)


class ProfileTransferUiTests(unittest.TestCase):
    """Les boutons Exporter/Importer et la boîte de sélection sont câblés."""

    def test_buttons_are_wired(self) -> None:
        root = Path(__file__).resolve().parents[1]
        html = (root / "web" / "settings.html").read_text(encoding="utf-8")
        script = (root / "web" / "app.js").read_text(encoding="utf-8")

        for element_id in (
            "profile-export",
            "profile-import",
            "export-dialog",
            "export-all",
            "export-rows",
            "export-summary",
            "export-cancel",
            "export-confirm",
        ):
            self.assertIn(f'id="{element_id}"', html)
            self.assertIn(f'$("{element_id}")', script)
        self.assertIn('id="profile-import-file"', html)
        self.assertIn("/api/profiles/export", script)
        self.assertIn("/api/profiles/import", script)
        # Export multiple : une requête, une ligne par profil sélectionné.
        self.assertIn("openExportDialog", script)
        self.assertIn("names=", script)


if __name__ == "__main__":
    unittest.main()


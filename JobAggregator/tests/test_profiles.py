"""Tests du renommage de profil : dossier, historique et script de collecte."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import profiles

BAT_MODEL = (
    '@echo off\r\n'
    'cd /d "%~dp0"\r\n'
    "title GalliJobs Search - collecte drone\r\n"
    'python main.py --profile drone %* >> "logs\\collecte_drone.log" 2>&1\r\n'
)


class RenameProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._saved = (config.PROFILES_DIR, config.BASE_DIR, config.LOG_DIR)
        config.PROFILES_DIR = root / "data" / "profiles"
        config.BASE_DIR = root
        config.LOG_DIR = root / "logs"
        config.PROFILES_DIR.mkdir(parents=True)
        config.LOG_DIR.mkdir(parents=True)

    def tearDown(self) -> None:
        config.PROFILES_DIR, config.BASE_DIR, config.LOG_DIR = self._saved
        self._tmp.cleanup()

    def _make_profile(self, slug: str, seen: int = 1) -> None:
        folder = config.PROFILES_DIR / slug
        folder.mkdir()
        (folder / "settings.json").write_text('{"search": {}}', encoding="utf-8")
        jobs = {f"offre-{index}": {} for index in range(seen)}
        (folder / "jobs_seen.json").write_text(
            json.dumps({"jobs": jobs}), encoding="utf-8"
        )

    def test_rename_moves_folder_and_history(self) -> None:
        self._make_profile("test", seen=3)

        result = profiles.rename_profile("test", "Ménage")

        self.assertEqual(result["old"], "test")
        self.assertEqual(result["new"], "menage")
        self.assertIsNone(result["bat"])
        self.assertEqual(profiles.list_profiles(), ["menage"])
        seen = json.loads(
            (config.PROFILES_DIR / "menage" / "jobs_seen.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(len(seen["jobs"]), 3)

    def test_rename_updates_collect_script_and_log(self) -> None:
        self._make_profile("drone")
        bat = config.BASE_DIR / "Collecte_drone.bat"
        bat.write_bytes(BAT_MODEL.encode())
        log = config.LOG_DIR / "collecte_drone.log"
        log.write_text("ancien journal", encoding="utf-8")

        result = profiles.rename_profile("drone", "drones")

        self.assertEqual(result["bat"], "Collecte_drones.bat")
        self.assertTrue(result["log"])
        self.assertFalse(bat.exists())
        content = (config.BASE_DIR / "Collecte_drones.bat").read_text(encoding="utf-8")
        self.assertIn("--profile drones", content)
        self.assertIn("collecte_drones.log", content)
        self.assertIn("collecte drones", content)
        self.assertNotIn("drone ", content)
        self.assertTrue((config.LOG_DIR / "collecte_drones.log").is_file())
        self.assertFalse(log.exists())

    def test_rename_rejects_invalid_names(self) -> None:
        self._make_profile("test")
        self._make_profile("autre")

        for name, new_name in (
            ("test", "  "),
            ("test", "test"),
            ("test", "autre"),
            ("inconnu", "menage"),
        ):
            with self.subTest(old=name, new=new_name):
                with self.assertRaises(ValueError):
                    profiles.rename_profile(name, new_name)

        self.assertEqual(profiles.list_profiles(), ["autre", "test"])


class ProfileEnabledTests(unittest.TestCase):
    """État Actif/Inactif d'un profil, sans toucher à ses réglages."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._saved = (config.PROFILES_DIR, config.BASE_DIR, config.LOG_DIR)
        config.PROFILES_DIR = root / "data" / "profiles"
        config.BASE_DIR = root
        config.LOG_DIR = root / "logs"
        config.PROFILES_DIR.mkdir(parents=True)
        config.LOG_DIR.mkdir(parents=True)

    def tearDown(self) -> None:
        config.PROFILES_DIR, config.BASE_DIR, config.LOG_DIR = self._saved
        self._tmp.cleanup()

    def test_profiles_are_enabled_by_default(self) -> None:
        profiles.ensure_profile("Ménage")
        profiles.ensure_profile("Drone")
        self.assertTrue(profiles.is_profile_enabled("menage"))
        self.assertEqual(profiles.enabled_profiles(), ["drone", "menage"])

    def test_disable_and_enable_profile(self) -> None:
        profiles.ensure_profile("Ménage")
        profiles.set_profile_enabled("menage", False)
        self.assertFalse(profiles.is_profile_enabled("menage"))
        self.assertEqual(profiles.enabled_profiles(), [])

        profiles.set_profile_enabled("menage", True)
        self.assertTrue(profiles.is_profile_enabled("menage"))


class CollectBatTests(unittest.TestCase):
    """Le script Collecte_<profil>.bat est créé avec le profil."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._saved = (config.PROFILES_DIR, config.BASE_DIR, config.LOG_DIR)
        config.PROFILES_DIR = root / "data" / "profiles"
        config.BASE_DIR = root
        config.LOG_DIR = root / "logs"
        config.PROFILES_DIR.mkdir(parents=True)
        config.LOG_DIR.mkdir(parents=True)

    def tearDown(self) -> None:
        config.PROFILES_DIR, config.BASE_DIR, config.LOG_DIR = self._saved
        self._tmp.cleanup()

    def test_create_profile_writes_collect_bat(self) -> None:
        profiles.create_profile("Ménage")

        bat = profiles.collect_bat("menage")
        self.assertTrue(bat.is_file())
        content = bat.read_bytes().decode("utf-8")
        self.assertTrue(content.startswith("@echo off"))
        self.assertIn("--profile menage", content)
        self.assertIn("collecte_menage.log", content)
        self.assertIn(r".venv\Scripts\python.exe", content)
        self.assertIn('set "PYTHONUTF8=1"', content)
        self.assertIn('set "PYTHONIOENCODING=utf-8"', content)
        self.assertIn("\r\n", content)

    def test_ensure_collect_bat_upgrades_generated_script(self) -> None:
        bat = profiles.collect_bat("menage")
        bat.write_text(
            '@echo off\r\npython main.py --profile menage %* >> "logs\\collecte_menage.log" 2>&1\r\n',
            encoding="utf-8",
        )
        profiles.ensure_collect_bat("menage")
        content = bat.read_text(encoding="utf-8")
        self.assertIn('set "PYTHONUTF8=1"', content)
        self.assertIn('set "PYTHONIOENCODING=utf-8"', content)

    def test_ensure_profile_writes_collect_bat(self) -> None:
        slug = profiles.ensure_profile("Test")

        self.assertEqual(slug, "test")
        self.assertTrue(profiles.collect_bat("test").is_file())

    def test_ensure_collect_bats_fills_missing_without_overwrite(self) -> None:
        (config.PROFILES_DIR / "menage").mkdir()
        (config.PROFILES_DIR / "drone").mkdir()
        existing = profiles.collect_bat("drone")
        existing.write_text("contenu personnalise", encoding="utf-8")

        created = profiles.ensure_collect_bats()

        self.assertEqual(created, ["menage"])
        self.assertTrue(profiles.collect_bat("menage").is_file())
        self.assertEqual(
            existing.read_text(encoding="utf-8"), "contenu personnalise"
        )

    def test_delete_profile_removes_collect_bat(self) -> None:
        profiles.create_profile("Archviz")
        profiles.create_profile("Ménage")
        bat = profiles.collect_bat("menage")
        self.assertTrue(bat.is_file())

        profiles.delete_profile("menage")

        self.assertFalse(bat.exists())
        self.assertEqual(profiles.list_profiles(), ["archviz"])


class ActiveProfileTests(unittest.TestCase):
    """Le profil actif est mémorisé entre deux lancements."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._saved = (config.PROFILES_DIR, config.ACTIVE_PROFILE_FILE)
        config.PROFILES_DIR = root / "profiles"
        config.ACTIVE_PROFILE_FILE = root / "active_profile.txt"
        (config.PROFILES_DIR / "archviz").mkdir(parents=True)
        (config.PROFILES_DIR / "drone").mkdir()

    def tearDown(self) -> None:
        config.PROFILES_DIR, config.ACTIVE_PROFILE_FILE = self._saved
        self._tmp.cleanup()

    def test_roundtrip(self) -> None:
        self.assertIsNone(profiles.load_active_profile())
        profiles.save_active_profile("drone")
        self.assertEqual(profiles.load_active_profile(), "drone")

    def test_unknown_profile_is_ignored(self) -> None:
        profiles.save_active_profile("inconnu")
        self.assertIsNone(profiles.load_active_profile())


if __name__ == "__main__":
    unittest.main()

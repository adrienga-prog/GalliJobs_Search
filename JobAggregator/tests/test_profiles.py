"""Tests du renommage de profil : dossier, historique et script de collecte."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import dedup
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
        log.write_text("journal existant", encoding="utf-8")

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


class FavoriteProfileTests(unittest.TestCase):
    """Les quatre premiers profils créés servent de favoris."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._saved = (
            config.PROFILES_DIR,
            config.BASE_DIR,
            config.LOG_DIR,
            config.FAVORITE_PROFILES_FILE,
        )
        config.PROFILES_DIR = root / "data" / "profiles"
        config.BASE_DIR = root
        config.LOG_DIR = root / "logs"
        config.FAVORITE_PROFILES_FILE = root / "data" / "favorite_profiles.json"
        config.PROFILES_DIR.mkdir(parents=True)
        config.LOG_DIR.mkdir(parents=True)

    def tearDown(self) -> None:
        (
            config.PROFILES_DIR,
            config.BASE_DIR,
            config.LOG_DIR,
            config.FAVORITE_PROFILES_FILE,
        ) = self._saved
        self._tmp.cleanup()

    def test_first_four_created_profiles_are_favorites(self) -> None:
        for name in ("zeta", "alpha", "beta", "gamma", "delta", "omega"):
            profiles.ensure_profile(name)
        created = {
            "zeta": 6,
            "alpha": 1,
            "beta": 2,
            "gamma": 3,
            "delta": 4,
            "omega": 5,
        }
        with mock.patch.object(
            profiles,
            "_profile_creation_time",
            side_effect=lambda path: created[path.name],
        ):
            favorites = profiles.favorite_profiles()

        self.assertEqual(favorites, ["alpha", "beta", "gamma", "delta"])

    def test_favorite_can_be_added_and_removed(self) -> None:
        for name in ("alpha", "beta", "gamma", "delta", "omega"):
            profiles.ensure_profile(name)
        created = {
            "alpha": 1,
            "beta": 2,
            "gamma": 3,
            "delta": 4,
            "omega": 5,
        }
        with mock.patch.object(
            profiles,
            "_profile_creation_time",
            side_effect=lambda path: created[path.name],
        ):
            profiles.favorite_profiles()
            profiles.set_profile_favorite("omega", True)
            self.assertIn("omega", profiles.favorite_profiles())
            profiles.set_profile_favorite("alpha", False)
            self.assertNotIn("alpha", profiles.favorite_profiles())

    def test_favorites_are_limited_to_six(self) -> None:
        names = ("a", "b", "c", "d", "e", "f", "g")
        for name in names:
            profiles.ensure_profile(name)
        created = {name: index for index, name in enumerate(names, start=1)}
        with mock.patch.object(
            profiles,
            "_profile_creation_time",
            side_effect=lambda path: created[path.name],
        ):
            profiles.favorite_profiles()
            profiles.set_profile_favorite("e", True)
            profiles.set_profile_favorite("f", True)
            with self.assertRaises(ValueError):
                profiles.set_profile_favorite("g", True)

    def test_unreadable_file_is_not_overwritten(self) -> None:
        """Un verrou ou un JSON incomplet ne doit pas réinitialiser les favoris."""
        for name in ("alpha", "beta"):
            profiles.ensure_profile(name)
        config.FAVORITE_PROFILES_FILE.write_text("pas du json", encoding="utf-8")
        created = {"alpha": 1, "beta": 2}

        with mock.patch.object(
            profiles,
            "_profile_creation_time",
            side_effect=lambda path: created[path.name],
        ):
            favorites = profiles.favorite_profiles()

        self.assertEqual(favorites, ["alpha", "beta"])
        self.assertEqual(
            config.FAVORITE_PROFILES_FILE.read_text(encoding="utf-8"),
            "pas du json",
        )
        with self.assertRaises(ValueError):
            profiles.set_profile_favorite("alpha", True)
        self.assertEqual(
            config.FAVORITE_PROFILES_FILE.read_text(encoding="utf-8"),
            "pas du json",
        )

    def test_temporarily_missing_profile_keeps_its_favorite(self) -> None:
        """Un profil absent de list_profiles() (renommage) ne perd pas son favori."""
        for name in ("alpha", "beta", "gamma"):
            profiles.ensure_profile(name)
        config.FAVORITE_PROFILES_FILE.write_text(
            json.dumps(["alpha", "beta", "gamma"]), encoding="utf-8"
        )

        with mock.patch.object(
            profiles, "list_profiles", return_value=["alpha", "beta"]
        ):
            profiles.set_profile_favorite("alpha", False)

        saved = json.loads(
            config.FAVORITE_PROFILES_FILE.read_text(encoding="utf-8")
        )
        self.assertEqual(saved, ["beta", "gamma"])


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

    def test_create_profile_starts_blank(self) -> None:
        profiles.create_profile("Vierge")

        settings_path = config.PROFILES_DIR / "vierge" / "settings.json"
        data = json.loads(settings_path.read_text(encoding="utf-8"))

        self.assertEqual(data["search"]["search_terms"], [])
        self.assertEqual(data["filters"]["title_keywords"], [])
        self.assertEqual(data["filters"]["description_keywords"], [])
        self.assertEqual(data["scoring"], {})
        self.assertFalse(
            (config.PROFILES_DIR / "vierge" / "jobs_seen.json").exists()
        )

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


class EnsureProfilesTests(unittest.TestCase):
    """Installation neuve : exemple livré, profils personnels jamais copiés."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._saved = (
            config.BASE_DIR,
            config.DATA_DIR,
            config.PROFILES_DIR,
            config.PROFILE_DIR,
        )
        config.BASE_DIR = root
        config.DATA_DIR = root / "data"
        config.PROFILES_DIR = config.DATA_DIR / "profiles"
        config.PROFILE_DIR = config.PROFILES_DIR / config.DEFAULT_PROFILE
        template = root / "profile_templates" / profiles.EXAMPLE_PROFILE
        template.mkdir(parents=True)
        (template / "settings.json").write_text(
            '{"search": {"location": "France"}}', encoding="utf-8"
        )

    def tearDown(self) -> None:
        (
            config.BASE_DIR,
            config.DATA_DIR,
            config.PROFILES_DIR,
            config.PROFILE_DIR,
        ) = self._saved
        self._tmp.cleanup()

    def test_fresh_install_seeds_example_profile(self) -> None:
        profiles.ensure_profiles()

        self.assertEqual(profiles.list_profiles(), [profiles.EXAMPLE_PROFILE])
        settings = json.loads(
            (
                config.PROFILES_DIR
                / profiles.EXAMPLE_PROFILE
                / "settings.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(settings["search"]["location"], "France")
        self.assertTrue(
            (config.BASE_DIR / f"Collecte_{profiles.EXAMPLE_PROFILE}.bat").is_file()
        )
        self.assertTrue(profiles.profiles_initialized())

    def test_existing_profiles_are_not_replaced(self) -> None:
        (config.PROFILES_DIR / "menage").mkdir(parents=True)

        profiles.ensure_profiles()

        self.assertEqual(profiles.list_profiles(), ["menage"])
        self.assertFalse(
            (config.PROFILES_DIR / profiles.EXAMPLE_PROFILE).exists()
        )
        self.assertTrue(profiles.profiles_initialized())

    def test_deleted_example_is_not_recreated(self) -> None:
        profiles.ensure_profiles()
        profiles.create_profile("perso")

        profiles.delete_profile(profiles.EXAMPLE_PROFILE)
        profiles.ensure_profiles()

        self.assertEqual(profiles.list_profiles(), ["perso"])
        self.assertFalse(
            (config.PROFILES_DIR / profiles.EXAMPLE_PROFILE).exists()
        )

class ShippedTemplateTests(unittest.TestCase):
    """Le modèle livré doit être présent, lisible et documenté dans le dépôt."""

    def _template(self) -> dict:
        template = (
            Path(__file__).resolve().parents[1]
            / "profile_templates"
            / profiles.EXAMPLE_PROFILE
            / "settings.json"
        )
        self.assertTrue(template.is_file())
        return json.loads(template.read_text(encoding="utf-8"))

    def test_example_template_is_valid(self) -> None:
        self.assertIn("search", self._template())

    def test_example_template_documents_a_trade(self) -> None:
        """Le modèle illustre une recherche complète (métier boulanger)."""
        data = self._template()
        self.assertTrue(set(data["search"]["sites"]) <= set(config.SITES))
        self.assertTrue(data["search"]["search_terms"])
        for key in (
            "title_keywords",
            "description_keywords",
            "reject_keywords",
            "description_reject_keywords",
        ):
            self.assertTrue(data["filters"][key], key)
        for key in ("title_scores", "description_scores", "penalty_scores"):
            self.assertTrue(data["scoring"][key], key)

    def test_example_template_keywords_are_normalised(self) -> None:
        """Mots-clés et malus suivent la normalisation de l'interface."""
        data = self._template()
        keywords = (
            list(data["filters"]["title_keywords"])
            + list(data["filters"]["description_keywords"])
            + list(data["filters"]["reject_keywords"])
            + list(data["filters"]["description_reject_keywords"])
            + list(data["scoring"]["title_scores"])
            + list(data["scoring"]["description_scores"])
            + list(data["scoring"]["penalty_scores"])
        )
        for keyword in keywords:
            self.assertEqual(keyword, dedup.normalize_text(keyword), keyword)

    def test_example_template_scores_are_signed(self) -> None:
        """Bonus positifs, malus négatifs : le scoring reste lisible."""
        scoring = self._template()["scoring"]
        for key in ("title_scores", "description_scores"):
            for keyword, points in scoring[key].items():
                self.assertGreater(points, 0, keyword)
        for keyword, points in scoring["penalty_scores"].items():
            self.assertLess(points, 0, keyword)


if __name__ == "__main__":
    unittest.main()

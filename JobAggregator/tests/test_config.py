"""Tests du pays Indeed (valeurs acceptées par JobSpy) et des bornes de réglages."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config


class IndeedCountryTests(unittest.TestCase):
    def test_valid_names(self) -> None:
        self.assertEqual(config.normalize_indeed_country("France"), "france")
        self.assertEqual(config.normalize_indeed_country("france"), "france")
        self.assertEqual(config.normalize_indeed_country("  UK "), "uk")
        self.assertEqual(config.normalize_indeed_country("usa"), "usa")

    def test_french_aliases(self) -> None:
        cases = {
            "Belgique": "belgium",
            "Suisse": "switzerland",
            "États-Unis": "usa",
            "Royaume-Uni": "uk",
            "Pays-Bas": "netherlands",
            "Allemagne": "germany",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(config.normalize_indeed_country(value), expected)

    def test_options_cover_jobspy_countries(self) -> None:
        from jobspy.model import Country

        options = config.indeed_country_options()
        values = [option["value"] for option in options]
        self.assertEqual(len(options), len(list(Country)))
        self.assertEqual(len(set(values)), len(values))
        self.assertEqual(set(values), {country.value for country in Country})
        for option in options:
            self.assertTrue(option["label"].strip())
            self.assertNotIn("_", option["label"])

    def test_options_are_sorted_by_label(self) -> None:
        labels = [
            config._country_key(option["label"])
            for option in config.indeed_country_options()
        ]
        self.assertEqual(labels, sorted(labels))

    def test_french_labels_for_common_countries(self) -> None:
        labels = {
            option["value"]: option["label"]
            for option in config.indeed_country_options()
        }
        self.assertEqual(labels["france"], "France")
        self.assertEqual(labels["belgium"], "Belgique")
        self.assertEqual(labels["switzerland"], "Suisse")
        self.assertEqual(labels["uk"], "Royaume-Uni")
        self.assertEqual(labels["usa"], "États-Unis")
        self.assertEqual(labels["türkiye"], "Turquie")

    def test_unknown_names(self) -> None:
        for value in ("", None, "zzz", "France métropolitaine"):
            with self.subTest(value=value):
                self.assertEqual(config.normalize_indeed_country(value), "")


class DistanceLimitTests(unittest.TestCase):
    """Bornes de la distance acceptées par l'interface."""

    def setUp(self) -> None:
        self._settings_file = config.SETTINGS_FILE

    def tearDown(self) -> None:
        # Recharge les réglages réels du profil actif.
        config.SETTINGS_FILE = self._settings_file
        config._apply_overrides()

    def _read_distance(self, distance: object) -> int:
        """Applique un settings.json temporaire et renvoie DISTANCE_KM."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(
                json.dumps({"search": {"distance_km": distance}}), encoding="utf-8"
            )
            config.SETTINGS_FILE = path
            config._apply_overrides()
        return config.DISTANCE_KM

    def test_distance_above_500_is_accepted(self) -> None:
        self.assertEqual(self._read_distance(800), 800)
        self.assertEqual(self._read_distance("1200"), 1200)

    def test_distance_is_capped_at_the_maximum(self) -> None:
        self.assertEqual(
            self._read_distance(config.DISTANCE_KM_MAX + 1), config.DISTANCE_KM_MAX
        )

    def test_distance_cannot_be_negative(self) -> None:
        self.assertEqual(self._read_distance(-50), config.DISTANCE_KM_MIN)

    def test_interface_input_allows_the_same_maximum(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        match = re.search(r'id="distance"[^>]*max="(\d+)"', html)
        self.assertIsNotNone(match, "champ Distance absent de settings.html")
        if match is None:  # pour les vérificateurs de type
            return
        self.assertEqual(int(match.group(1)), config.DISTANCE_KM_MAX)


class SearchTermsSettingsTests(unittest.TestCase):
    """Un profil neuf conserve une liste de termes vide."""

    def setUp(self) -> None:
        self._settings_file = config.SETTINGS_FILE

    def tearDown(self) -> None:
        config.SETTINGS_FILE = self._settings_file
        config._apply_overrides()

    def test_empty_terms_are_not_replaced_by_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(
                json.dumps({"search": {"search_terms": []}}), encoding="utf-8"
            )
            config.SETTINGS_FILE = path
            config._apply_overrides()

        self.assertEqual(config.SEARCH_TERMS, [])


class FranceTravailCredentialsTests(unittest.TestCase):
    """Identifiants France Travail : fichier local prioritaire sur l'environnement."""

    def test_local_file_is_used_before_environment(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "france_travail.json"
            path.write_text(
                json.dumps(
                    {"client_id": "fichier-id", "client_secret": "fichier-secret"}
                ),
                encoding="utf-8",
            )
            with (
                mock.patch.object(
                    config, "FRANCE_TRAVAIL_CREDENTIALS_FILE", path
                ),
                mock.patch.dict(
                    os.environ,
                    {
                        "FRANCE_TRAVAIL_CLIENT_ID": "env-id",
                        "FRANCE_TRAVAIL_CLIENT_SECRET": "env-secret",
                    },
                ),
            ):
                credentials = config.france_travail_credentials()

        self.assertEqual(
            credentials,
            {"client_id": "fichier-id", "client_secret": "fichier-secret"},
        )

    def test_environment_is_used_without_local_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "france_travail.json"
            with (
                mock.patch.object(
                    config, "FRANCE_TRAVAIL_CREDENTIALS_FILE", path
                ),
                mock.patch.dict(
                    os.environ,
                    {
                        "FRANCE_TRAVAIL_CLIENT_ID": "env-id",
                        "FRANCE_TRAVAIL_CLIENT_SECRET": "env-secret",
                    },
                ),
            ):
                credentials = config.france_travail_credentials()

        self.assertEqual(
            credentials, {"client_id": "env-id", "client_secret": "env-secret"}
        )


class GeoExclusionSettingsTests(unittest.TestCase):
    """Exclusions géographiques : valeurs autorisées et plafond de deux."""

    def setUp(self) -> None:
        self._settings_file = config.SETTINGS_FILE

    def tearDown(self) -> None:
        config.SETTINGS_FILE = self._settings_file
        config._apply_overrides()

    def _read_exclusions(self, value: object) -> list[str]:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(
                json.dumps({"search": {"geo_exclusions": value}}), encoding="utf-8"
            )
            config.SETTINGS_FILE = path
            config._apply_overrides()
        return list(config.GEO_EXCLUSIONS)

    def test_two_exclusions_are_accepted(self) -> None:
        self.assertEqual(
            self._read_exclusions(["dom_tom", "corse"]), ["dom_tom", "corse"]
        )

    def test_third_exclusion_is_ignored(self) -> None:
        self.assertEqual(
            self._read_exclusions(["dom_tom", "metropole", "corse"]),
            ["dom_tom", "metropole"],
        )

    def test_unknown_and_duplicate_values_are_ignored(self) -> None:
        self.assertEqual(
            self._read_exclusions(["corse", "corse", "inconnue"]), ["corse"]
        )

    def test_interface_has_four_choices(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        self.assertEqual(html.count('name="geo-exclusion"'), 4)
        self.assertIn("Ignorer les DOM TOM", html)
        self.assertIn("Ignorer France métropolitaine", html)
        self.assertIn("Ignorer la Corse", html)
        self.assertIn("Ignorer international", html)

    def test_interface_has_server_lifecycle_buttons(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        self.assertIn('id="stop-server"', html)
        self.assertIn('class="danger"', html)
        self.assertLess(
            html.index('id="restart-server"'),
            html.index('id="stop-server"'),
        )
        self.assertIn('class="activity-button-wrap"', html)
        self.assertIn('class="server-controls"', html)
        self.assertIn("<span>Serveur</span>", html)
        self.assertIn(">Relancer</button>", html)
        self.assertIn(">Arrêter</button>", html)


    def test_interface_has_header_toggles(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        self.assertIn('id="debug-toggle"', html)
        self.assertIn('id="theme-toggle"', html)
        self.assertNotIn('id="theme-select"', html)
        self.assertNotIn('id="debug-log"', html)
        self.assertLess(
            html.index('id="debug-toggle"'), html.index('class="help-link"')
        )
        self.assertLess(
            html.index('class="help-link"'), html.index('id="theme-toggle"')
        )


    def test_interface_has_save_bar(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        self.assertIn('id="save-bar"', html)
        self.assertIn("Enregistrer les modifications", html)
        self.assertLess(
            html.index('id="save-bar"'),
            html.index('<script src="/app.js">'),
        )
        self.assertEqual(html.count('id="save"'), 1)

    def test_interface_credits_jobspy(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        self.assertIn('class="site-credit"', html)
        self.assertIn("Propulsé par <strong>JobSpy</strong>", html)
        self.assertIn("https://github.com/speedyapply/JobSpy", html)
        self.assertIn('rel="noopener noreferrer"', html)

    def test_international_setting_is_loaded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(
                json.dumps({"search": {"international": True}}), encoding="utf-8"
            )
            config.SETTINGS_FILE = path
            config._apply_overrides()
            self.assertTrue(config.INTERNATIONAL)


class KeywordFilterInterfaceTests(unittest.TestCase):
    def test_interface_distinguishes_search_terms_and_filter_keywords(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        self.assertIn("Termes de recherche", html)
        self.assertNotIn("(envoyés aux sites)", html)
        self.assertNotIn("Chaque ligne lance une recherche différente", html)
        self.assertNotIn('id="filter-with-search-terms"', html)
        self.assertNotIn(
            "Utiliser les termes de recherche comme mots-clés autorisés", html
        )
        self.assertIn('id="search-term-keywords"', html)
        self.assertIn(
            "Les termes de recherche renseignés plus haut sont envoyés aux sites",
            html,
        )
        self.assertIn("pour éliminer un maximum de bruit.", html)
        self.assertIn("Une offre est rejetée dès qu’un mot interdit", html)
        self.assertNotIn("Inutile de recopier les termes de recherche", html)
        self.assertEqual(html.count("Une offre est rejetée"), 1)
        self.assertLess(
            html.index("Les termes de recherche renseignés plus haut"),
            html.index('id="search-term-keywords"'),
        )
        self.assertLess(
            html.index("Une offre est rejetée"),
            html.index('id="keywords"'),
        )
        self.assertIn("Mots-clés autorisés supplémentaires (facultatif)", html)
        self.assertIn('id="generate-keywords"', html)
        self.assertIn('id="france-travail-client-id"', html)
        self.assertIn('id="france-travail-client-secret"', html)
        self.assertIn("France Travail — identifiants API", html)
        self.assertLess(
            html.index('id="terms"'), html.index('id="search-term-keywords"')
        )


class LayoutInterfaceTests(unittest.TestCase):
    def test_profile_and_schedule_are_separate_equal_cards(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        self.assertIn('<div class="profile-schedule">', html)
        self.assertIn('<section class="card profile-card">', html)
        self.assertIn('<section id="schedule-card" class="card">', html)
        self.assertIn('class="profile-actions"', html)
        self.assertIn('id="favorite-profiles"', html)
        self.assertIn("Profils favoris", html)
        self.assertIn('id="profile-favorite"', html)
        self.assertNotIn('id="profile-duplicate"', html)
        self.assertIn('aria-label="Ajouter un profil"', html)
        self.assertIn('id="schedule-current-frequency"', html)
        self.assertIn('id="schedule-current-profile"', html)
        self.assertNotIn("Ce réglage est propre au profil courant", html)
        self.assertLess(
            html.index('id="schedule-next-run"'),
            html.index('id="schedule-interval"'),
        )
        self.assertLess(
            html.index('class="profilebar"'), html.index('id="schedule-card"')
        )
        self.assertLess(
            html.index('id="schedule-card"'), html.index('id="schedule-banner"')
        )


if __name__ == "__main__":
    unittest.main()

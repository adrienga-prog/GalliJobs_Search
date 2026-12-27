"""Tests du pays Indeed (valeurs acceptées par JobSpy) et des bornes de réglages."""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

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

    def test_country_is_deduced_from_the_location(self) -> None:
        cases = {
            "France": "france",
            "Allemagne": "germany",
            "Belgique": "belgium",
            "États-Unis": "usa",
            "Royaume-Uni": "uk",
            "Paris": "france",
            "Île-de-France": "france",
            "Lyon, France": "france",
            "Paris, Belgique": "belgium",
            "Berlin, Allemagne": "germany",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(
                    config.indeed_country_for_location(value), expected
                )

    def test_country_defaults_to_france(self) -> None:
        for value in ("", None, "   ", "zzz"):
            with self.subTest(value=value):
                self.assertEqual(config.indeed_country_for_location(value), "france")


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


class GeoExclusionSettingsTests(unittest.TestCase):
    """Exclusions géographiques : valeurs autorisées et plafond de trois."""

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

    def test_three_exclusions_are_accepted(self) -> None:
        self.assertEqual(
            self._read_exclusions(["dom_tom", "metropole", "corse"]),
            ["dom_tom", "metropole", "corse"],
        )

    def test_fourth_exclusion_is_ignored(self) -> None:
        self.assertEqual(
            self._read_exclusions(
                ["dom_tom", "metropole", "corse", "international"]
            ),
            ["dom_tom", "metropole", "corse"],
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
        self.assertIn('<span id="server-title">Serveur</span>', html)
        self.assertIn(">Relancer</button>", html)
        self.assertIn(">Arrêter</button>", html)


    def test_interface_has_header_toggles(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        self.assertIn('id="debug-toggle"', html)
        self.assertIn('id="theme-toggle"', html)
        self.assertNotIn('id="theme-select"', html)
        self.assertNotIn('id="debug-log"', html)
        # Une seule pastille pour le journal : elle télécharge le fichier, la
        # pastille « Télécharger » séparée n'existe plus.
        self.assertNotIn('id="debug-download"', html)
        self.assertNotIn(">Télécharger</a>", html)
        # Plus d'état pressé : la pastille ne reste pas allumée après le clic.
        start = html.index('id="debug-toggle"')
        tag = html[html.rindex("<button", 0, start):html.index(">", start)]
        self.assertNotIn("aria-pressed", tag)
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
            "Les termes de recherche renseignés plus haut servent à collecter les",
            html,
        )
        self.assertIn("mots-clés interdits : dès que l’un", html)
        self.assertIn("ATTENTION : Une offre est rejetée dès qu’un mot interdit", html)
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
        self.assertIn("Mots-clés supplémentaires — Titre", html)
        self.assertIn("Mots-clés supplémentaires — description", html)
        self.assertIn("Mots-clés interdits — Titre", html)
        self.assertIn("Mots-clés interdits — description", html)
        self.assertIn('id="generate-keywords"', html)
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

    def test_search_grid_lays_out_terms_fields_and_sources(self) -> None:
        # La textarea occupe la gauche de la grille de recherche, les quatre
        # champs de localisation le centre et les sources la droite : les trois
        # blocs sont côte à côte, sur la même rangée.
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        start = html.index('class="grid search-grid"')
        block = html[start : html.index('id="geo-exclusions"')]
        positions = []
        for field_id in (
            'id="country"',
            'id="reference-city"',
            'id="distance"',
            'id="days"',
        ):
            self.assertIn(field_id, block)
            positions.append(block.index(field_id))
        self.assertEqual(positions, sorted(positions))
        # Le menu des pays est le seul champ géographique : le champ texte
        # « Localisation » a été retiré (son libellé sert de localisation).
        self.assertNotIn('id="location"', html)
        self.assertIn('class="field search-terms-field"', block)
        self.assertIn('class="field sites-fieldset search-sources-field"', block)
        self.assertNotIn('class="grid three"', block)
        # La liste reste celle de JobSpy, le seul référentiel accepté par
        # Indeed et Glassdoor.
        self.assertIn(
            '<select id="country" aria-label="Pays recherché (localisation et '
            'site Indeed / Glassdoor)"></select>',
            block,
        )
        self.assertNotIn("menu déroulant</span>", html)
        # Les sources ferment la grille (elles suivent « Ancienneté max ») et
        # les exclusions géographiques arrivent juste après la grille fermée.
        self.assertLess(block.index('id="days"'), block.index('name="site"'))
        self.assertRegex(
            html, r'</fieldset>\s*</div>\s*<fieldset id="geo-exclusions"'
        )
        css = (config.BASE_DIR / "web" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".search-terms-field > textarea { height: 100%; }", css)
        self.assertIn(
            "--grid-search: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.15fr);", css
        )
        self.assertIn(
            ".search-grid > .search-terms-field { grid-column: 1 / -1; }", css
        )

    def test_collect_settings_are_not_exposed_in_the_interface(self) -> None:
        # Le délai entre requêtes et les offres max sont des constantes de
        # config.py : la carte « Collecte et délais » a été retirée de la page
        # et le formulaire n'envoie plus ces valeurs (le serveur applique ses
        # valeurs par défaut, 3 s et 30 offres).
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        self.assertNotIn('id="search-delay"', html)
        self.assertNotIn('id="results-wanted"', html)
        self.assertNotIn("Collecte et délais", html)
        script = (config.BASE_DIR / "web" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn('$("search-delay")', script)
        self.assertNotIn('$("results-wanted")', script)
        self.assertNotIn("search_delay_seconds:", script)
        self.assertNotIn("results_wanted:", script)
        self.assertEqual(config.SEARCH_DELAY_SECONDS, 3.0)
        self.assertEqual(config.RESULTS_WANTED, 30)

    def test_country_select_is_the_only_geographic_field(self) -> None:
        # Le menu « Pays » propose toute la liste JobSpy (les seuls pays
        # acceptés par Indeed et Glassdoor) et sert aussi de localisation :
        # son libellé part dans search.location.
        script = (config.BASE_DIR / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function renderCountries()", script)
        self.assertNotIn('"Automatique (déduit de la localisation)"', script)
        self.assertIn("countriesState.forEach((country) => {", script)
        self.assertIn("function countryLabel(value)", script)
        self.assertIn("function countryForLocation(location)", script)
        self.assertIn("function setCountry(value, location)", script)
        self.assertIn('country_indeed: country,', script)
        self.assertIn("location: countryLabel(country),", script)
        self.assertIn('international: country !== "france",', script)


class FranceTravailRemovalTests(unittest.TestCase):
    """France Travail est retiré du produit : sites, secrets et documentation."""

    @staticmethod
    def _web_page(name: str) -> str:
        root = Path(__file__).resolve().parents[1]
        return (root / "web" / name).read_text(encoding="utf-8")

    def test_site_lists_have_no_france_travail(self) -> None:
        import collector

        for sites in (
            config.SITES,
            config.CUSTOM_SITES,
            config.FETCH_DESCRIPTIONS_SITES,
            sorted(collector.VALID_SITES),
        ):
            with self.subTest(sites=tuple(sites)):
                self.assertNotIn("francetravail", sites)

    def test_credentials_helpers_are_gone(self) -> None:
        for name in (
            "france_travail_credentials",
            "reload_france_travail_credentials",
            "FRANCE_TRAVAIL_CREDENTIALS_FILE",
            "FRANCE_TRAVAIL_CLIENT_ID",
            "FRANCE_TRAVAIL_CLIENT_SECRET",
            "FRANCE_TRAVAIL_SCOPE",
            "FRANCE_TRAVAIL_TOKEN_URL",
            "FRANCE_TRAVAIL_API_URL",
        ):
            with self.subTest(name=name):
                self.assertFalse(hasattr(config, name))

    def test_settings_page_has_no_france_travail_controls(self) -> None:
        html = self._web_page("settings.html")
        self.assertNotIn('value="francetravail"', html)
        self.assertNotIn('id="france-travail-client-id"', html)
        self.assertNotIn('id="france-travail-client-secret"', html)
        self.assertNotIn("France Travail", html)

    def test_manual_has_no_france_travail_section(self) -> None:
        html = self._web_page("manual.html")
        self.assertNotIn("France Travail", html)
        self.assertNotIn("francetravail.io", html)

    def test_script_has_no_france_travail_credentials(self) -> None:
        script = self._web_page("app.js")
        self.assertNotIn("france_travail", script)
        self.assertNotIn("france-travail-client", script)

    def test_obsolete_custom_source_is_ignored(self) -> None:
        import custom_sources

        with self.assertLogs("custom_sources", level="ERROR"):
            frame = custom_sources.collect("francetravail", "3d", 5, False)
        self.assertTrue(frame.empty)


if __name__ == "__main__":
    unittest.main()

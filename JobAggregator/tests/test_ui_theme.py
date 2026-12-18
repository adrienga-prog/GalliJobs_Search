"""Tests du backoffice de personnalisation (couleurs et textes).

Lancer : python tests/test_ui_theme.py
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import ui_theme
import webapp


class ThemeTestCase(unittest.TestCase):
    """Isole le fichier de personnalisation dans un dossier temporaire."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        patcher = mock.patch.object(config, "DATA_DIR", self.data_dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_theme(self, data: object) -> None:
        ui_theme.theme_path().write_text(
            json.dumps(data), encoding="utf-8"
        )


class DefaultsTests(ThemeTestCase):
    def test_defaults_come_from_stylesheet(self) -> None:
        defaults = ui_theme.default_colors()

        self.assertEqual(defaults["--bg"], "#0a0b0e")
        self.assertEqual(defaults["--accent"], "#4f8cff")
        self.assertEqual(defaults["--text"], "#e7ebf3")
        self.assertEqual(set(defaults), set(ui_theme.COLOR_NAMES))
        # Les valeurs lues sont de vraies couleurs (aucun repli silencieux).
        self.assertNotIn(ui_theme.FALLBACK_COLOR, [defaults[n] for n in ("--bg", "--accent")])

    def test_variables_payload_lists_every_color(self) -> None:
        payload = ui_theme.variables_payload()

        self.assertEqual(len(payload), len(ui_theme.COLOR_VARIABLES))
        first = payload[0]
        self.assertEqual(first["name"], "--bg")
        self.assertEqual(first["default"], "#0a0b0e")
        self.assertTrue(first["label"])
        self.assertTrue(first["group"])

    def test_state_without_file(self) -> None:
        state = ui_theme.public_state()

        self.assertEqual(state["colors"], {})
        self.assertEqual(state["texts"], {})
        self.assertFalse(state["custom"])
        self.assertEqual(state["file"], str(self.data_dir / ui_theme.UI_THEME_FILE_NAME))


class SaveColorsTests(ThemeTestCase):
    def test_save_persists_color(self) -> None:
        state = ui_theme.save(colors={"--accent": "#ff7a00"})

        self.assertEqual(state["colors"], {"--accent": "#ff7a00"})
        self.assertTrue(state["custom"])
        written = json.loads(ui_theme.theme_path().read_text(encoding="utf-8"))
        self.assertEqual(written["colors"]["--accent"], "#ff7a00")

    def test_save_keeps_texts_when_only_colors_are_sent(self) -> None:
        ui_theme.save(texts={"#run-now": "Lancer"})

        state = ui_theme.save(colors={"--bg": "#101010"})

        self.assertEqual(state["texts"], {"#run-now": "Lancer"})
        self.assertEqual(state["colors"], {"--bg": "#101010"})

    def test_default_value_is_not_stored(self) -> None:
        state = ui_theme.save(colors={"--accent": ui_theme.default_colors()["--accent"]})

        self.assertEqual(state["colors"], {})
        self.assertFalse(ui_theme.theme_path().exists())

    def test_unknown_variable_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            ui_theme.save(colors={"--inconnu": "#ffffff"})

        self.assertFalse(ui_theme.theme_path().exists())

    def test_invalid_color_is_refused(self) -> None:
        for value in ("rouge", "#12345", "javascript:alert(1)", "rgb(1,2)", "#fff;}"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    ui_theme.save(colors={"--bg": value})

        self.assertFalse(ui_theme.theme_path().exists())

    def test_function_colors_are_accepted(self) -> None:
        state = ui_theme.save(colors={"--profilebar-bg": "rgba(10, 20, 30, 0.5)"})

        self.assertEqual(
            state["colors"]["--profilebar-bg"], "rgba(10, 20, 30, 0.5)"
        )


class SaveTextsTests(ThemeTestCase):
    def test_save_persists_text(self) -> None:
        state = ui_theme.save(texts={"#run-now": "Lancer une collecte"})

        self.assertEqual(state["texts"], {"#run-now": "Lancer une collecte"})
        written = json.loads(ui_theme.theme_path().read_text(encoding="utf-8"))
        self.assertEqual(written["texts"]["#run-now"], "Lancer une collecte")

    def test_empty_text_removes_override(self) -> None:
        ui_theme.save(texts={"#run-now": "Lancer"})

        state = ui_theme.save(texts={"#run-now": "  "})

        self.assertEqual(state["texts"], {})
        self.assertFalse(ui_theme.theme_path().exists())

    def test_nth_of_type_selector_is_accepted(self) -> None:
        selector = ".card:nth-of-type(2) h2"
        state = ui_theme.save(texts={selector: "Paramètres"})

        self.assertIn(selector, state["texts"])

    def test_selector_generated_by_the_picker_is_accepted(self) -> None:
        # Le backoffice construit un chemin CSS (nth-of-type) en cliquant sur
        # un texte : ce sélecteur doit passer la validation du serveur.
        selector = "main div:nth-of-type(2) section:nth-of-type(1) h2"
        self.assertTrue(ui_theme.valid_selector(selector))

        state = ui_theme.save(texts={selector: "Titre de test"})

        self.assertIn(selector, state["texts"])

    def test_invalid_selector_is_refused(self) -> None:
        for selector in ("", "a{}", "#a;color:red", "<script>", "x" * 300):
            with self.subTest(selector=selector[:20]):
                with self.assertRaises(ValueError):
                    ui_theme.save(texts={selector: "Texte"})

        self.assertFalse(ui_theme.theme_path().exists())

    def test_too_long_text_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            ui_theme.save(texts={"#run-now": "x" * (ui_theme.MAX_TEXT_LENGTH + 1)})

    def test_html_is_kept_as_text(self) -> None:
        # Le texte est appliqué avec textContent : les chevrons restent affichés.
        state = ui_theme.save(texts={"#run-now": "<b>Lancer</b>"})

        self.assertEqual(state["texts"]["#run-now"], "<b>Lancer</b>")


class LoadResilienceTests(ThemeTestCase):
    def test_invalid_file_is_ignored(self) -> None:
        ui_theme.theme_path().write_text("{ pas du json", encoding="utf-8")

        state = ui_theme.load()

        self.assertEqual(state, {"colors": {}, "texts": {}})

    def test_invalid_entries_are_filtered(self) -> None:
        self.write_theme(
            {
                "colors": {"--bg": "rouge", "--inconnu": "#fff", "--accent": "#123456"},
                "texts": {"#run-now": "Lancer", "a{}": "Invalide", "#text": ""},
            }
        )

        state = ui_theme.load()

        self.assertEqual(state["colors"], {"--accent": "#123456"})
        self.assertEqual(state["texts"], {"#run-now": "Lancer"})

    def test_reset_removes_file(self) -> None:
        ui_theme.save(colors={"--bg": "#101010"}, texts={"#run-now": "Lancer"})

        state = ui_theme.reset()

        self.assertEqual(state["colors"], {})
        self.assertEqual(state["texts"], {})
        self.assertFalse(ui_theme.theme_path().exists())
        self.assertFalse(state["custom"])


class AdminPickerWiringTests(unittest.TestCase):
    """Le backoffice permet de cliquer un texte ou une zone de couleur."""

    @classmethod
    def setUpClass(cls) -> None:
        web = config.BASE_DIR / "web"
        cls.html = (web / "admin.html").read_text(encoding="utf-8")
        cls.script = (web / "admin.js").read_text(encoding="utf-8")
        cls.css = (web / "admin.css").read_text(encoding="utf-8")

    def test_two_pick_modes_replace_the_checkbox(self) -> None:
        self.assertIn('id="admin-pick-text"', self.html)
        self.assertIn('id="admin-pick-color"', self.html)
        self.assertIn('aria-pressed="false"', self.html)
        self.assertNotIn('id="admin-pick"', self.html)
        self.assertIn("function setPickMode(mode)", self.script)
        self.assertIn("selectColorElement(event.target)", self.script)
        self.assertIn("selectTextElement(event.target)", self.script)

    def test_selection_panel_edits_text_and_colors(self) -> None:
        for needle in (
            'id="admin-selection"',
            'id="admin-selection-selector"',
            'id="admin-selection-text"',
            'id="admin-selection-value"',
            'id="admin-selection-apply"',
            'id="admin-selection-revert"',
            'id="admin-selection-colors"',
            'id="admin-selection-color-list"',
        ):
            self.assertIn(needle, self.html)
        for function in (
            "function selectTextElement(element)",
            "function selectColorElement(element)",
            "function renderElementColors()",
            "function buildElementColorRow(entry, variables)",
            "function elementColorEntries(element)",
            "function variableColorEntries()",
            "function matchingVariables(color, entries)",
            "function parseColor(value)",
        ):
            self.assertIn(function, self.script)
        # Les cartes ont un fond en dégradé : la détection lit background-image.
        self.assertIn("backgroundImage", self.script)

    def test_stylesheet_blocks_are_balanced(self) -> None:
        # Un bloc .admin-status non fermé imbriquait tout le panneau droit.
        self.assertEqual(self.css.count("{"), self.css.count("}"))

    def test_every_id_used_by_the_script_exists_in_the_page(self) -> None:
        ids = set(re.findall(r'id="([^"]+)"', self.html))
        used = set(re.findall(r'\$\("([^"]+)"\)', self.script))
        self.assertTrue(used)
        self.assertEqual(used - ids, set())


class AdminHttpTests(ThemeTestCase):
    """Le backoffice et son API sont servis par le vrai handler HTTP."""

    def setUp(self) -> None:
        super().setUp()
        # Le backoffice est réservé à la machine autorisée : les tests jouent
        # le rôle de cette machine, avec une adresse fictive.
        mac = mock.patch.object(
            webapp, "backoffice_mac", return_value="001122334455"
        )
        mac.start()
        self.addCleanup(mac.stop)
        authorized = mock.patch.object(
            webapp, "_client_macs", return_value={"001122334455"}
        )
        authorized.start()
        self.addCleanup(authorized.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), webapp.SettingsHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        host, port = self.server.server_address[:2]
        self.base_url = f"http://{host}:{port}"

    def get(self, path: str) -> tuple[int, str, str]:
        with urllib.request.urlopen(f"{self.base_url}{path}", timeout=5) as response:
            return (
                response.status,
                response.headers.get("Content-Type") or "",
                response.read().decode("utf-8"),
            )

    def post(self, path: str, payload: dict) -> tuple[int, dict]:
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_admin_page_and_assets_are_served(self) -> None:
        for path, needle in (
            ("/admin", "Backoffice"),
            ("/admin.html", "admin.js"),
            ("/admin.js", "applyStateToFrame"),
            ("/admin.css", "admin-layout"),
        ):
            with self.subTest(path=path):
                status, _content_type, body = self.get(path)
                self.assertEqual(status, 200)
                self.assertIn(needle, body)
        self.assertIn("text/html", self.get("/admin")[1])
        self.assertIn("javascript", self.get("/admin.js")[1])
        self.assertIn("text/css", self.get("/admin.css")[1])

    def test_settings_page_links_to_backoffice(self) -> None:
        status, _content_type, body = self.get("/")

        self.assertEqual(status, 200)
        self.assertIn('href="/admin"', body)

    def test_api_get_then_post_then_reset(self) -> None:
        status, data = self.post(
            "/api/ui",
            {"colors": {"--bg": "#101010"}, "texts": {"#run-now": "Lancer"}},
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["colors"], {"--bg": "#101010"})
        self.assertEqual(data["texts"], {"#run-now": "Lancer"})

        status, content_type, body = self.get("/api/ui")
        self.assertEqual(status, 200)
        self.assertIn("application/json", content_type)
        payload = json.loads(body)
        self.assertEqual(payload["colors"], {"--bg": "#101010"})
        self.assertTrue(payload["custom"])

        status, data = self.post("/api/ui/reset", {})
        self.assertEqual(status, 200)
        self.assertEqual(data["colors"], {})
        self.assertEqual(data["texts"], {})
        self.assertFalse(data["custom"])

    def test_api_post_rejects_invalid_color(self) -> None:
        request = urllib.request.Request(
            f"{self.base_url}/api/ui",
            data=json.dumps({"colors": {"--bg": "rouge"}}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request, timeout=5)

        self.assertEqual(raised.exception.code, 400)
        payload = json.loads(raised.exception.read().decode("utf-8"))
        self.assertIn("--bg", payload["errors"][0])
        self.assertFalse(ui_theme.theme_path().exists())


class PageWiringTests(unittest.TestCase):
    """La page des réglages doit appliquer la personnalisation enregistrée."""

    def test_settings_page_applies_cached_colors(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")

        self.assertIn("galliJobsUiTheme", html)

    def test_app_js_fetches_theme(self) -> None:
        script = (config.BASE_DIR / "web" / "app.js").read_text(encoding="utf-8")

        self.assertIn('api("/api/ui")', script)
        self.assertIn("applyUiColors", script)
        self.assertIn("applyUiTexts", script)


def _relative_luminance(hex_color: str) -> float:
    """Luminance relative WCAG d'une couleur #rrggbb."""
    channels = []
    for index in (1, 3, 5):
        value = int(hex_color[index:index + 2], 16) / 255
        channels.append(
            value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
        )
    red, green, blue = channels
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast_ratio(first: str, second: str) -> float:
    """Rapport de contraste WCAG entre deux couleurs #rrggbb."""
    lighter, darker = sorted(
        (_relative_luminance(first), _relative_luminance(second)), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)


class StylesheetTestCase(unittest.TestCase):
    """Charge style.css une fois et extrait un bloc de règle CSS."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.css = (config.BASE_DIR / "web" / "style.css").read_text(
            encoding="utf-8"
        )

    def rule_block(self, selector: str) -> str:
        start = self.css.index(selector)
        return self.css[start:self.css.index("}", start)]

    def declaration(self, rule: str, name: str) -> re.Match[str] | None:
        """Valeur hexadécimale d'une propriété du bloc (ex. « color »)."""
        return re.search(
            rf"^\s*{name}:\s*(#[0-9a-fA-F]{{6}});", rule, re.MULTILINE
        )


class ActivityButtonContrastTests(StylesheetTestCase):
    """Thème clair : le bouton « Activité » désactivé doit rester lisible.

    Serveur arrêté : le bouton est désactivé. En thème clair --muted vaut
    blanc, si bien que le libellé blanc disparaissait sur la pastille blanche.
    Le thème sombre garde son état d'origine.
    """

    LIGHT_SELECTOR = ':root[data-theme="light"] button.activity:disabled,'

    def test_dark_theme_rule_keeps_its_original_tokens(self) -> None:
        rule = self.rule_block("button.activity:disabled,")

        self.assertIn("var(--muted)", rule)
        self.assertIn("opacity: 0.55", rule)

    def test_light_theme_override_avoids_the_white_muted_color(self) -> None:
        rule = self.rule_block(self.LIGHT_SELECTOR)

        self.assertNotIn("var(--muted)", rule)
        self.assertIn("opacity: 1", rule)

    def test_light_theme_override_contrast_is_readable(self) -> None:
        rule = self.rule_block(self.LIGHT_SELECTOR)
        background = self.declaration(rule, "background")
        color = self.declaration(rule, "color")

        self.assertIsNotNone(background, rule)
        self.assertIsNotNone(color, rule)
        assert background is not None and color is not None
        self.assertGreaterEqual(
            _contrast_ratio(background.group(1), color.group(1)), 4.5
        )


class ErrorBadgeTests(StylesheetTestCase):
    """Pastille rouge : texte blanc sur fond rouge franc en thème clair seul."""

    LIGHT_SELECTOR = ':root[data-theme="light"] .badge.err {'

    def test_dark_theme_rule_keeps_its_soft_tokens(self) -> None:
        rule = self.rule_block(".badge.err {")

        self.assertIn("var(--danger-soft-text)", rule)
        self.assertIn("var(--danger-soft-bg)", rule)

    def test_light_theme_error_badge_is_white_on_solid_red(self) -> None:
        rule = self.rule_block(self.LIGHT_SELECTOR)

        self.assertNotIn("--danger-soft-bg", rule)
        color = self.declaration(rule, "color")
        background = self.declaration(rule, "background")
        self.assertIsNotNone(color, rule)
        self.assertIsNotNone(background, rule)
        assert color is not None and background is not None
        self.assertEqual(color.group(1).lower(), "#ffffff")

        red = int(background.group(1)[1:3], 16)
        green = int(background.group(1)[3:5], 16)
        blue = int(background.group(1)[5:7], 16)
        # Un rouge franc, pas le voile translucide qui se fondait dans la carte.
        self.assertGreater(red, 150)
        self.assertGreater(red - green, 80)
        self.assertGreater(red - blue, 80)
        self.assertGreaterEqual(
            _contrast_ratio(background.group(1), color.group(1)), 4.5
        )


class DefaultButtonHoverTests(StylesheetTestCase):
    """Boutons au fond par défaut : fond plus clair au survol et au clic."""

    HOVER_SELECTOR = "button:where(:hover:not(:disabled))"
    ACTIVE_SELECTOR = "button:where(:active:not(:disabled))"

    def _mix_percent(self, selector: str) -> int:
        """Part de --button-bg dans le mélange (le reste est du blanc)."""
        rule = self.rule_block(selector)
        match = re.search(r"var\(--button-bg\)\s+(\d+)%", rule)

        self.assertIsNotNone(match, rule)
        assert match is not None
        return int(match.group(1))

    def test_hover_lightens_the_background(self) -> None:
        rule = self.rule_block(self.HOVER_SELECTOR)

        self.assertIn("color-mix(in srgb, var(--button-bg)", rule)
        self.assertIn("white)", rule)
        self.assertLess(self._mix_percent(self.HOVER_SELECTOR), 100)

    def test_click_lightens_more_than_hover(self) -> None:
        self.assertLess(
            self._mix_percent(self.ACTIVE_SELECTOR),
            self._mix_percent(self.HOVER_SELECTOR),
        )

    def test_disabled_buttons_do_not_lighten(self) -> None:
        for selector in (self.HOVER_SELECTOR, self.ACTIVE_SELECTOR):
            self.assertIn(":not(:disabled)", selector)


class FavoriteProfileHighlightTests(StylesheetTestCase):
    """Le profil favori courant est signalé par un filet, pas par un fond bleu."""

    SELECTOR = ".favorite-profiles button.current {"

    def test_current_profile_keeps_the_default_background(self) -> None:
        rule = self.rule_block(self.SELECTOR)

        self.assertNotIn("background", rule)
        self.assertNotIn("--text-on-primary", rule)

    def test_current_profile_uses_an_accent_border(self) -> None:
        rule = self.rule_block(self.SELECTOR)

        # Le reset global force `border: 0` : le filet doit être complet et
        # `!important`, sinon il n'a aucune épaisseur.
        self.assertIn(
            "border: var(--border-width) solid var(--accent) !important", rule
        )


class DisabledButtonTests(StylesheetTestCase):
    """Un bouton désactivé doit se voir, même sans style dédié."""

    SELECTOR = "button:disabled {"

    def test_disabled_button_is_dimmed(self) -> None:
        rule = self.rule_block(self.SELECTOR)

        self.assertIn("opacity: 0.55", rule)
        self.assertIn("cursor: not-allowed", rule)


class HistoryStatColorTests(StylesheetTestCase):
    """Les compteurs de l'historique reprennent le fond du résumé de collecte."""

    def test_history_stat_uses_the_run_summary_background(self) -> None:
        rule = self.rule_block(".history-stat {")

        self.assertIn("background: var(--log-bg)", rule)
        # Le résumé de collecte applique ce même fond à ses compteurs.
        self.assertIn(
            ".run-summary-card .run-summary-stat { background: var(--log-bg); }",
            self.css,
        )

    def test_light_override_is_no_longer_needed(self) -> None:
        self.assertNotIn(
            ':root[data-theme="light"] .history-stat:not(.history-stat-discord)',
            self.css,
        )


if __name__ == "__main__":
    unittest.main()



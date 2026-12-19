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
        self.assertEqual(state["colors_light"], {})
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

        self.assertEqual(state, {"colors": {}, "colors_light": {}, "texts": {}})

    def test_invalid_entries_are_filtered(self) -> None:
        self.write_theme(
            {
                "colors": {"--bg": "rouge", "--inconnu": "#fff", "--accent": "#123456"},
                "colors_light": {"--bg": "#101010", "--panel": "pas une couleur"},
                "texts": {"#run-now": "Lancer", "a{}": "Invalide", "#text": ""},
            }
        )

        state = ui_theme.load()

        self.assertEqual(state["colors"], {"--accent": "#123456"})
        self.assertEqual(state["colors_light"], {"--bg": "#101010"})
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

    def test_clicked_colour_is_edited_through_its_variables(self) -> None:
        """Un clic = une couleur + un champ ; la variable change partout."""
        # Une seule valeur appliquée à TOUTES les variables qui portent la
        # couleur : l'élément cliqué n'est jamais modifié directement.
        self.assertIn("names.forEach((name) => setColor(name, cleaned))", self.script)
        self.assertIn('vars.className = "element-color-vars"', self.script)
        # Plus de menu « quelle variable modifier ? ».
        self.assertNotIn("element-color-variable", self.script)
        self.assertNotIn("element-color-variable", self.css)

    def test_colour_without_exact_match_falls_back_to_css_rules(self) -> None:
        """Teinte arrondie ou color-mix : la variable vient des règles CSS."""
        self.assertIn("function declaredColorVariables(doc, element, matchProperty, hoverState = false)", self.script)
        # Les raccourcis avec var() sont lus dans le texte de la règle.
        self.assertIn("String(rule.cssText || \"\")", self.script)
        self.assertNotIn("style.getPropertyValue(property)", self.script)

    def test_background_of_the_parent_block_is_clickable(self) -> None:
        """Cliquer le texte d'un encadré doit proposer le fond du bloc."""
        self.assertIn('owner === element ? "Fond" : "Fond (bloc)"', self.script)
        self.assertIn("owner = owner.parentElement;", self.script)

    def test_unknown_colour_offers_a_reload(self) -> None:
        self.assertIn('reload.className = "element-color-reload"', self.script)
        self.assertIn("window.location.reload()", self.script)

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

    def test_api_saves_light_colors_separately(self) -> None:
        status, data = self.post(
            "/api/ui",
            {
                "colors": {"--bg": "#101010"},
                "colors_light": {"--bg": "#202020"},
            },
        )

        self.assertEqual(status, 200)
        self.assertEqual(data["colors"], {"--bg": "#101010"})
        self.assertEqual(data["colors_light"], {"--bg": "#202020"})

        _status, _content_type, body = self.get("/api/ui")
        payload = json.loads(body)
        self.assertEqual(payload["colors_light"], {"--bg": "#202020"})
        self.assertEqual(payload["defaults_light"]["--bg"], "#586881")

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


def _blend(hex_color: str, background: str, alpha: float) -> str:
    """Mélange sRGB d'une teinte translucide posée sur un fond opaque."""
    channels = []
    for index in (1, 3, 5):
        foreground = int(hex_color[index:index + 2], 16)
        base = int(background[index:index + 2], 16)
        channels.append(round(foreground * alpha + base * (1 - alpha)))
    return "#" + "".join(f"{value:02x}" for value in channels)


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

    def test_current_profile_uses_a_dedicated_ring(self) -> None:
        rule = self.rule_block(self.SELECTOR)

        # Le filet a sa propre variable : ni --accent ni le bouton « Ajouter ».
        self.assertIn(
            "border: var(--border-width) solid var(--favorite-ring) !important", rule
        )
        self.assertNotIn("var(--accent)", rule)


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


class GlowParallaxTests(StylesheetTestCase):
    """Le halo d'arrière-plan remonte légèrement quand la page défile."""

    def test_glow_translation_is_driven_by_the_scroll_token(self) -> None:
        rule = self.rule_block("body::before {")

        self.assertIn(
            "translate: 0 calc(var(--page-glow-scroll) * "
            "var(--page-glow-parallax) * -1);",
            rule,
        )
        # `translate` complète le `transform` : la dérive animée du halo n'est
        # pas écrasée par la parallaxe, les deux se cumulent.
        self.assertIn("transform: translateX(-50%);", rule)
        self.assertIn("animation: page-glow-drift", rule)

    def test_parallax_amplitude_is_visible_but_light(self) -> None:
        token = re.search(r"--page-glow-parallax:\s*(\d+)px;", self.css)

        self.assertIsNotNone(token)
        assert token is not None
        # Assez pour se voir au défilement, sans que la lueur quitte l'écran :
        # au-delà de ~140px elle s'éteint au lieu de glisser.
        self.assertGreaterEqual(int(token.group(1)), 90)
        self.assertLessEqual(int(token.group(1)), 200)

    def test_scroll_token_starts_at_zero(self) -> None:
        self.assertIn("--page-glow-scroll: 0;", self.css)

    def test_reduced_motion_disables_the_parallax(self) -> None:
        rule = self.rule_block("@media (prefers-reduced-motion: reduce) {\n  body::before {")

        self.assertIn("animation: none;", rule)
        self.assertIn("translate: 0;", rule)

    def test_app_js_updates_the_token_on_scroll(self) -> None:
        script = (config.BASE_DIR / "web" / "app.js").read_text(encoding="utf-8")

        self.assertIn("function initGlowParallax()", script)
        self.assertIn('"--page-glow-scroll"', script)
        self.assertIn(
            'window.addEventListener("scroll", requestGlowParallax, '
            '{ passive: true });',
            script,
        )
        self.assertIn("initGlowParallax();", script)

    def test_manual_page_has_the_same_parallax(self) -> None:
        html = (config.BASE_DIR / "web" / "manual.html").read_text(encoding="utf-8")

        self.assertIn('"--page-glow-scroll"', html)
        self.assertIn("prefers-reduced-motion: reduce", html)


class TopbarGlassTests(StylesheetTestCase):
    """Barre du haut en verre dépoli : translucide, arrière-plan très flouté."""

    def test_topbar_background_is_translucent(self) -> None:
        rule = self.rule_block(".topbar {")

        self.assertIn("color-mix(", rule)
        self.assertIn("var(--topbar-bg) var(--topbar-bg-alpha)", rule)
        self.assertIn("transparent", rule)
        # La teinte du thème reste la base : le backoffice peut la changer.
        self.assertNotIn("background: var(--topbar-bg);", rule)

    def test_topbar_uses_the_theme_gradient(self) -> None:
        rule = self.rule_block(".topbar {")

        # Couleur unie puis dégradé de thème : l'image est posée après, sinon
        # le raccourci `background` la remettrait à `none`.
        self.assertIn("background-color: color-mix(", rule)
        self.assertIn("background-image: var(--topbar-bg-image);", rule)
        self.assertIn("--topbar-bg-image: none;", self.css)

    def test_light_theme_gradient_hugs_the_page_background(self) -> None:
        light = self.rule_block(':root[data-theme="light"] {')
        background = re.search(r"--bg:\s*(#[0-9a-f]{6});", light, re.I)

        self.assertIn("--topbar-bg-image: linear-gradient(", light)
        self.assertIn("color-mix(", light)
        self.assertIsNotNone(background)
        assert background is not None
        base = background.group(1)
        # « Très légèrement différente du fond » : chaque extrémité du dégradé
        # reste à moins de 32 niveaux par canal du fond de page.
        for token in ("--topbar-bg-top", "--topbar-bg-bottom"):
            tint = re.search(rf"{token}:\s*(#[0-9a-f]{{6}});", light, re.I)
            self.assertIsNotNone(tint, token)
            assert tint is not None
            gaps = [
                abs(int(tint.group(1)[i:i + 2], 16) - int(base[i:i + 2], 16))
                for i in (1, 3, 5)
            ]
            self.assertLessEqual(max(gaps), 32, f"{token} trop éloigné du fond")

    def test_light_brand_title_stays_readable_on_the_gradient(self) -> None:
        rule = self.rule_block(':root[data-theme="light"] .brand-title {')
        color = re.search(r"color:\s*(#[0-9a-f]{6})", rule, re.I)
        light = self.rule_block(':root[data-theme="light"] {')
        alpha_match = re.search(r"--topbar-bg-alpha:\s*(\d+)%", light)
        background = re.search(r"--bg:\s*(#[0-9a-f]{6});", light, re.I)

        self.assertIsNotNone(color)
        self.assertIsNotNone(alpha_match)
        self.assertIsNotNone(background)
        assert color is not None and alpha_match is not None and background is not None
        alpha = int(alpha_match.group(1)) / 100
        for token in ("--topbar-bg-top", "--topbar-bg-bottom"):
            tint = re.search(rf"{token}:\s*(#[0-9a-f]{{6}});", light, re.I)
            assert tint is not None
            effective = _blend(tint.group(1), background.group(1), alpha)
            self.assertGreaterEqual(
                _contrast_ratio(color.group(1), effective),
                4.5,
                f"titre illisible sur {token}",
            )

    def test_logo_stays_light_in_both_themes(self) -> None:
        # Les deux headers sont sombres (dégradé bleu ardoise en thème clair) :
        # le logo clair sert partout, plus de bascule de logo par thème.
        self.assertIn(".brand-logo-light { display: none; }", self.css)
        self.assertNotIn(':root[data-theme="light"] .brand-logo-dark', self.css)
        self.assertNotIn(':root[data-theme="light"] .brand-logo-light', self.css)

    def test_topbar_blurs_what_scrolls_behind(self) -> None:
        rule = self.rule_block(".topbar {")

        self.assertIn("backdrop-filter: blur(var(--topbar-blur))", rule)
        self.assertIn("saturate(var(--topbar-saturate))", rule)

    def test_blur_is_strong(self) -> None:
        match = re.search(r"--topbar-blur:\s*(\d+)px;", self.css)

        self.assertIsNotNone(match)
        assert match is not None
        # « Très flou » : le contenu qui défile dessous ne doit pas rester lisible.
        self.assertGreaterEqual(int(match.group(1)), 16)
        self.assertLessEqual(int(match.group(1)), 40)

    def test_both_themes_keep_some_opacity(self) -> None:
        dark = re.search(r"^  --topbar-bg-alpha:\s*(\d+)%;", self.css, re.MULTILINE)
        light_block = self.rule_block(':root[data-theme="light"] {')
        light = re.search(r"--topbar-bg-alpha:\s*(\d+)%;", light_block)

        self.assertIsNotNone(dark)
        self.assertIsNotNone(light)
        assert dark is not None and light is not None
        for value in (int(dark.group(1)), int(light.group(1))):
            # Assez de teinte pour que le titre et les boutons restent lisibles.
            self.assertGreaterEqual(value, 50)
            self.assertLessEqual(value, 85)


class DebugLogPillTests(StylesheetTestCase):
    """La pastille « Journal de débogage » télécharge le fichier, sans reste allumée."""

    def test_no_separate_download_pill(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        script = (config.BASE_DIR / "web" / "app.js").read_text(encoding="utf-8")

        self.assertNotIn('id="debug-download"', html)
        self.assertNotIn('$("debug-download")', script)

    def test_pill_downloads_the_log_directly(self) -> None:
        script = (config.BASE_DIR / "web" / "app.js").read_text(encoding="utf-8")

        self.assertIn("function triggerDebugDownload()", script)
        self.assertIn('link.href = "/debug.log"', script)
        self.assertIn('link.download = "galliJobs-debug.log"', script)
        self.assertIn("function downloadDebugJournal()", script)
        # L'ancienne action (ouvrir le dossier via PowerShell) n'est plus appelée.
        self.assertNotIn('api("/api/debug/open"', script)

    def test_pill_keeps_no_highlight(self) -> None:
        script = (config.BASE_DIR / "web" / "app.js").read_text(encoding="utf-8")

        # Plus d'état pressé ni de règle CSS qui allume la pastille.
        self.assertNotIn('#debug-toggle[aria-pressed="true"]', self.css)
        self.assertNotIn('button.setAttribute("aria-pressed"', script.split(
            "function renderDebugStatus", 1
        )[1].split("function ", 1)[0])


class LightThemeColorsTests(ThemeTestCase):
    """Le thème clair a ses propres couleurs, indépendantes du sombre."""

    def test_light_defaults_come_from_the_light_block(self) -> None:
        dark = ui_theme.default_colors("dark")
        light = ui_theme.default_colors("light")

        self.assertEqual(dark["--bg"], "#0a0b0e")
        self.assertEqual(dark["--accent"], "#4f8cff")
        self.assertEqual(light["--bg"], "#586881")
        self.assertEqual(light["--accent"], "#2f6fed")
        self.assertEqual(light["--muted"], "#ffffff")

    def test_light_inherits_the_dark_values_it_does_not_override(self) -> None:
        dark = ui_theme.default_colors("dark")
        light = ui_theme.default_colors("light")

        # --primary n'est pas redéfini dans le bloc clair : même valeur.
        self.assertEqual(light["--primary"], dark["--primary"])

    def test_variables_payload_exposes_both_defaults(self) -> None:
        first = ui_theme.variables_payload()[0]

        self.assertEqual(first["default"], "#0a0b0e")
        self.assertEqual(first["default_light"], "#586881")

    def test_saving_light_keeps_dark_untouched(self) -> None:
        ui_theme.save(colors={"--bg": "#111111"})

        state = ui_theme.save(colors_light={"--bg": "#222222"})

        self.assertEqual(state["colors"], {"--bg": "#111111"})
        self.assertEqual(state["colors_light"], {"--bg": "#222222"})
        written = json.loads(ui_theme.theme_path().read_text(encoding="utf-8"))
        self.assertEqual(written["colors"], {"--bg": "#111111"})
        self.assertEqual(written["colors_light"], {"--bg": "#222222"})

    def test_same_variable_keeps_two_independent_values(self) -> None:
        ui_theme.save(
            colors={"--accent": "#ff0000"},
            colors_light={"--accent": "#00ff00"},
        )

        state = ui_theme.load()

        self.assertEqual(state["colors"]["--accent"], "#ff0000")
        self.assertEqual(state["colors_light"]["--accent"], "#00ff00")

    def test_light_default_value_is_not_stored(self) -> None:
        state = ui_theme.save(colors_light={"--bg": "#586881"})

        self.assertEqual(state["colors_light"], {})
        self.assertFalse(ui_theme.theme_path().exists())

    def test_light_alone_marks_the_theme_as_custom(self) -> None:
        state = ui_theme.save(colors_light={"--bg": "#123456"})

        self.assertTrue(state["custom"])

    def test_invalid_light_color_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            ui_theme.save(colors_light={"--bg": "rouge"})

        self.assertFalse(ui_theme.theme_path().exists())

    def test_clearing_light_keeps_dark(self) -> None:
        ui_theme.save(colors={"--bg": "#111111"}, colors_light={"--bg": "#222222"})

        state = ui_theme.save(colors_light={})

        self.assertEqual(state["colors"], {"--bg": "#111111"})
        self.assertEqual(state["colors_light"], {})


    def test_info_cartouches_have_their_own_variable(self) -> None:
        """Les blocs d'information (ⓘ) se règlent comme les autres surfaces."""
        self.assertIn("--info-bg", ui_theme.COLOR_NAMES)
        dark = ui_theme.default_colors("dark")
        light = ui_theme.default_colors("light")
        self.assertEqual(dark["--info-bg"], "#1a2334")
        self.assertEqual(light["--info-bg"], "#354664")

    def test_info_cartouches_are_painted_with_the_variable(self) -> None:
        css = (config.BASE_DIR / "web" / "style.css").read_text(encoding="utf-8")
        start = css.index(".cartouche {")
        rule = css[start:css.index("}", start)]
        self.assertIn("background: var(--info-bg);", rule)

    def test_clearer_colours_are_read_from_a_canvas(self) -> None:
        """color-mix() sort en « color(srgb …) » : seuls les canaux sont fiables."""
        script = (config.BASE_DIR / "web" / "admin.js").read_text(encoding="utf-8")

        self.assertIn("getImageData(0, 0, 1, 1)", script)
        self.assertIn("willReadFrequently", script)

    def test_matching_compares_exact_channels(self) -> None:
        script = (config.BASE_DIR / "web" / "admin.js").read_text(encoding="utf-8")

        # Deux teintes voisines (un niveau d'écart) ne doivent pas fusionner.
        self.assertIn("Math.round(one.r) === Math.round(other.r)", script)
        self.assertNotIn("Math.abs(one.r - other.r) <= 1", script)


class KnownColorNamesTests(ThemeTestCase):
    """Une variable de couleur du CSS est modifiable même hors de la liste."""

    def test_css_colour_variable_is_accepted(self) -> None:
        self.assertIn("--info-border", ui_theme.known_color_names())
        self.assertNotIn("--info-border", ui_theme.COLOR_NAMES)

        state = ui_theme.save(colors={"--info-border": "#123456"})

        self.assertEqual(state["colors"]["--info-border"], "#123456")

    def test_non_colour_variable_is_refused(self) -> None:
        self.assertNotIn("--font-body", ui_theme.known_color_names())
        with self.assertRaises(ValueError):
            ui_theme.save(colors={"--font-body": "#ffffff"})

    def test_listed_variables_are_all_accepted(self) -> None:
        known = ui_theme.known_color_names()

        self.assertTrue(set(ui_theme.COLOR_NAMES).issubset(known))


class LightThemeWiringTests(unittest.TestCase):
    """Le navigateur et le backoffice séparent bien les deux thèmes."""

    def setUp(self) -> None:
        web = config.BASE_DIR / "web"
        self.script = (web / "app.js").read_text(encoding="utf-8")
        self.admin = (web / "admin.js").read_text(encoding="utf-8")
        self.html = (web / "settings.html").read_text(encoding="utf-8")

    def test_page_applies_two_css_blocks(self) -> None:
        self.assertIn(':root[data-theme="light"] {', self.script)
        self.assertIn("colors_light", self.script)
        self.assertIn("ui-theme-colors", self.script)
        # Un style en ligne sur :root écraserait les deux thèmes.
        self.assertNotIn("style.setProperty(name, value)", self.script)

    def test_cache_applies_both_themes_before_the_first_render(self) -> None:
        self.assertIn("ui-theme-colors", self.html)
        self.assertIn("stored.colors_light", self.html)

    def test_backoffice_edits_the_theme_shown_in_the_preview(self) -> None:
        self.assertIn("colors_light", self.admin)
        self.assertIn("function editingColors()", self.admin)
        self.assertIn("default_light", self.admin)
        self.assertIn("state.theme = theme", self.admin)
        self.assertIn("colors_light: state.colors_light", self.admin)


    def test_stale_server_is_detected_and_saving_is_blocked(self) -> None:
        """Un serveur pas relancé ne doit pas effacer un thème à l'enregistrement."""
        self.assertIn("const lightSupported = data.colors_light !== undefined;", self.admin)
        self.assertIn("state.serverSupportsLight = lightSupported;", self.admin)
        self.assertIn("if (!lightSupported) {", self.admin)
        self.assertIn("Enregistrement bloqué", self.admin)
        self.assertIn("relancez l'application", self.admin)

    def test_backoffice_lists_only_colours(self) -> None:
        """Pastille, valeur et « ↺ » : ni groupes, ni noms de variables."""
        css = (config.BASE_DIR / "web" / "admin.css").read_text(encoding="utf-8")

        self.assertNotIn("admin-group-title", self.admin)
        self.assertNotIn("color-name", self.admin)
        self.assertNotIn("admin-group-title", css)
        self.assertNotIn("color-name", css)
        # Le nom reste accessible au survol.
        self.assertIn("row.title = `${item.name} — ${item.label}`;", self.admin)
        self.assertNotIn("Ces couleurs s'appliquent au", self.html)


class ButtonColourVariablesTests(StylesheetTestCase):
    """Chaque famille de boutons a ses variables : pas de lien par la teinte."""

    def test_pills_have_their_own_colours(self) -> None:
        rule = self.rule_block(".help-link,\n.topbar-pill {")

        self.assertIn("background: var(--pill-bg);", rule)
        self.assertIn("color: var(--pill-text);", rule)
        self.assertIn("var(--pill-border)", rule)
        self.assertNotIn("var(--button-bg)", rule)

    def test_pill_hover_uses_its_own_token(self) -> None:
        rule = self.rule_block(".help-link:hover,\n.topbar-pill:hover {")

        self.assertIn("background: var(--pill-bg-hover);", rule)

    def test_danger_button_keeps_its_dedicated_tokens(self) -> None:
        rule = self.rule_block("button.danger {")

        self.assertIn("background: var(--danger-button-bg);", rule)

    def test_keyword_chips_have_their_own_colours(self) -> None:
        tag = self.rule_block(".keyword-tag {")
        toggle = self.rule_block(".keyword-toggle {")

        self.assertIn("background: var(--chip-bg);", tag)
        self.assertIn("color: var(--chip-text);", tag)
        self.assertNotIn("var(--button-bg)", tag)
        self.assertIn("background: var(--chip-bg);", toggle)
        self.assertIn("color: var(--chip-text);", toggle)
        self.assertNotIn("var(--button-bg)", toggle)

    def test_chips_are_editable_in_the_backoffice(self) -> None:
        self.assertIn("--chip-bg", ui_theme.COLOR_NAMES)
        self.assertIn("--chip-text", ui_theme.COLOR_NAMES)

    def test_tokens_are_editable_in_the_backoffice(self) -> None:
        for name in (
            "--pill-bg",
            "--pill-text",
            "--pill-border",
            "--pill-bg-hover",
            "--danger-button-bg",
            "--danger-button-text",
            "--danger-button-border",
            "--danger-button-hover",
        ):
            self.assertIn(name, ui_theme.COLOR_NAMES)


class ColourPickingOrderTests(unittest.TestCase):
    """Le backoffice cible la variable précise avant de comparer les teintes."""

    def setUp(self) -> None:
        self.script = (config.BASE_DIR / "web" / "admin.js").read_text(encoding="utf-8")

    def test_most_specific_rule_wins(self) -> None:
        self.assertIn("function selectorSpecificity(selector)", self.script)
        self.assertIn("score === best", self.script)

    def test_rules_are_checked_before_the_colour_match(self) -> None:
        declared = self.script.index("declaredColorVariables(\n        doc,")
        colour = self.script.index("matchingVariables(entry.color, variables)")

        self.assertLess(declared, colour)

    def test_shortcut_declarations_are_read_from_the_stylesheet_source(self) -> None:
        """`background: var(--x)` perd son var() dans le CSSOM."""
        self.assertIn('fetch("/style.css", { cache: "no-store" })', self.script)
        self.assertIn("function sourceColorVariables(element, matchProperty, hoverState = false)", self.script)
        self.assertIn("const ruleText = String(rule.cssText || \"\");", self.script)
        # La source est consultée avant le repli sur le CSSOM.
        source = self.script.index("const fromSource = sourceColorVariables(")
        fallback = self.script.index("return bestScoreNames(scores);", source)
        self.assertLess(source, fallback)


    def test_hover_colours_are_listed_next_to_the_normal_one(self) -> None:
        """Un bouton affiche sa couleur normale ET sa couleur de survol."""
        self.assertIn("function declaredColorVariables(doc, element, matchProperty, hoverState = false)", self.script)
        self.assertIn("function sourceColorVariables(element, matchProperty, hoverState = false)", self.script)
        # L'état normal ignore les règles :hover (le curseur reste sur l'élément).
        self.assertIn("if (!hoverState && withHover) {", self.script)
        for label in ("Fond (survol)", "Texte (survol)", "Bordure (survol)"):
            self.assertIn(label, self.script)
        # Une variable déjà affichée par l'état normal n'est pas répétée.
        self.assertIn("used.has(names[0])", self.script)

    def test_cascade_order_breaks_specificity_ties(self) -> None:
        self.assertIn("score * 1000000 + order", self.script)
        self.assertIn("order += 1;", self.script)


class ActivityColourTests(StylesheetTestCase):
    """Le bouton « Activité » garde son bleu dans les deux thèmes."""

    def test_active_state_uses_its_own_tokens(self) -> None:
        rule = self.rule_block('button.activity[aria-pressed="true"] {')

        self.assertIn("background: var(--activity-bg-active);", rule)
        self.assertIn("color: var(--activity-text);", rule)
        self.assertNotIn("var(--accent)", rule)

    def test_idle_and_hover_states_are_dedicated(self) -> None:
        idle = self.rule_block("button.activity {")
        hover = self.rule_block("button.activity:hover {")

        self.assertIn("background: var(--activity-bg);", idle)
        self.assertIn("background: var(--activity-bg-hover);", hover)

    def test_tokens_are_identical_in_both_themes(self) -> None:
        dark = ui_theme.default_colors("dark")
        light = ui_theme.default_colors("light")

        for name in (
            "--activity-bg",
            "--activity-bg-hover",
            "--activity-bg-active",
            "--activity-bg-active-hover",
            "--activity-text",
        ):
            self.assertEqual(dark[name], light[name], name)

    def test_favourite_ring_is_white_in_both_themes(self) -> None:
        dark = ui_theme.default_colors("dark")
        light = ui_theme.default_colors("light")

        self.assertEqual(dark["--favorite-ring"], "#ffffff")
        self.assertEqual(light["--favorite-ring"], "#ffffff")
        for name in ("--activity-bg-active", "--favorite-ring"):
            self.assertIn(name, ui_theme.COLOR_NAMES)


class RestartButtonTests(StylesheetTestCase):
    """Le bouton « Relancer » n'est pas lié au bouton Favoris."""

    def test_restart_uses_its_own_tokens(self) -> None:
        rule = self.rule_block("#restart-server.warning {")

        self.assertIn("background: var(--restart-bg);", rule)
        self.assertNotIn("var(--warning)", rule)
        hover = self.rule_block("#restart-server.warning:hover {")
        self.assertIn("background: var(--restart-bg-hover);", hover)

    def test_favourites_keep_the_warning_colour(self) -> None:
        rule = self.rule_block("#profile-favorite.favorite-on {")

        self.assertIn("background: var(--warning);", rule)

    def test_tokens_are_editable_in_the_backoffice(self) -> None:
        for name in ("--restart-bg", "--restart-bg-hover"):
            self.assertIn(name, ui_theme.COLOR_NAMES)

    def test_comments_are_stripped_before_parsing(self) -> None:
        script = (config.BASE_DIR / "web" / "admin.js").read_text(encoding="utf-8")

        # Un commentaire collé à un sélecteur le rend inanalysable.
        self.assertIn("/\\/\\*[\\s\\S]*?\\*\\//g", script)


class ChipIndependenceTests(StylesheetTestCase):
    """Les puces ne partagent aucune teinte par défaut avec le reste."""

    def test_default_tones_are_all_distinct(self) -> None:
        dark = ui_theme.default_colors("dark")
        light = ui_theme.default_colors("light")

        for values, names in (
            (dark, ("--chip-bg", "--pill-bg", "--button-bg")),
            (light, ("--chip-bg", "--pill-bg", "--button-bg")),
            (dark, ("--chip-text", "--muted", "--text")),
            (light, ("--chip-text", "--muted", "--text")),
        ):
            tones = [values[name].lower() for name in names]
            self.assertEqual(len(set(tones)), len(tones), names)

    def test_credit_uses_its_own_tokens(self) -> None:
        mark = self.rule_block(".site-credit-mark {")
        strong = self.rule_block(".site-credit-title strong {")
        link = self.rule_block(".site-credit-link {")

        # Le crédit JobSpy n'utilise ni --chip-bg ni --chip-text.
        for rule in (mark, strong, link):
            self.assertNotIn("var(--chip-bg)", rule)
            self.assertNotIn("var(--chip-text)", rule)


class BlockIconAndCreditTests(StylesheetTestCase):
    """Pictos des blocs en une couleur, et lien du crédit en blanc."""

    def test_card_icons_are_monochrome_and_tinted(self) -> None:
        rule = self.rule_block(".card-icon {")

        self.assertIn("color: var(--card-icon);", rule)
        self.assertIn("font-variant-emoji: text;", rule)
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")
        self.assertEqual(html.count('class="card-icon"'), 9)
        self.assertIn("&#xFE0E;", html)

    def test_icon_colour_is_white_in_both_themes(self) -> None:
        dark = ui_theme.default_colors("dark")
        light = ui_theme.default_colors("light")

        self.assertEqual(dark["--card-icon"], "#ffffff")
        self.assertEqual(light["--card-icon"], "#ffffff")
        self.assertIn("--card-icon", ui_theme.COLOR_NAMES)

    def test_every_icon_uses_a_monochrome_glyph(self) -> None:
        """🧹 n'a pas de glyphe texte sur Windows : remplacé par ✂."""
        html = (config.BASE_DIR / "web" / "settings.html").read_text(encoding="utf-8")

        self.assertNotIn("🧹", html)
        self.assertIn("✂&#xFE0E;", html)

    def test_credit_link_text_is_white_without_background_change(self) -> None:
        rule = self.rule_block(".site-credit-link {")

        self.assertIn("color: var(--credit-link-text);", rule)
        self.assertIn("background: var(--button-bg);", rule)
        self.assertNotIn("var(--accent)", rule)
        self.assertEqual(
            ui_theme.default_colors("light")["--credit-link-text"], "#ffffff"
        )


class UpdateLaterButtonTests(StylesheetTestCase):
    """« Plus tard » : sans fond et contour vert en thème sombre seulement."""

    def test_dark_theme_rule_is_transparent_with_green_outline(self) -> None:
        rule = self.rule_block(':root:not([data-theme="light"]) #update-later {')

        self.assertIn("background: transparent;", rule)
        self.assertIn("box-shadow: 0 0 0 var(--border-width) var(--primary);", rule)
        self.assertIn("border-color: var(--primary);", rule)

    def test_light_theme_is_not_touched(self) -> None:
        css = (config.BASE_DIR / "web" / "style.css").read_text(encoding="utf-8")

        self.assertNotIn(':root[data-theme="light"] #update-later', css)
        self.assertNotIn(':root[data-theme="light"] .update-banner-actions', css)


if __name__ == "__main__":
    unittest.main()



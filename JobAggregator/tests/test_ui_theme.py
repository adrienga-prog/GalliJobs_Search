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
        # le rôle de cette machine, quelle que soit la carte réseau réelle.
        authorized = mock.patch.object(
            webapp,
            "_client_macs",
            return_value={webapp._normalize_mac(webapp.BACKOFFICE_MAC)},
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


if __name__ == "__main__":
    unittest.main()


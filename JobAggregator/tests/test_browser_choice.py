"""Tests du choix du navigateur piloté par Playwright (sans navigateur).

Lancer : python tests/test_browser_choice.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import browser_choice


def fake_windows_dirs(root: Path) -> dict[str, str]:
    """Variables d'environnement pointant vers des dossiers simulés."""
    return {
        "ProgramFiles": str(root / "pf"),
        "ProgramFiles(x86)": str(root / "pf86"),
        "LOCALAPPDATA": str(root / "lad"),
    }


class TempDirsTestCase(unittest.TestCase):
    """Isole la détection : les dossiers d'installation sont simulés."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        patcher = mock.patch.dict(os.environ, fake_windows_dirs(self.root))
        patcher.start()
        self.addCleanup(patcher.stop)

    def touch(self, relative: str) -> Path:
        """Crée un faux exécutable et renvoie son chemin."""
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
        return path


class InstalledPathTests(TempDirsTestCase):
    """Détection des navigateurs installés sur le poste."""

    def test_nothing_installed(self) -> None:
        self.assertEqual(browser_choice.installed_executable("msedge"), None)
        self.assertEqual(browser_choice.available(), [])

    def test_edge_found_in_program_files_x86(self) -> None:
        self.touch("pf86/Microsoft/Edge/Application/msedge.exe")

        choice = browser_choice.detect("msedge")

        self.assertIsNotNone(choice)
        assert choice is not None
        self.assertEqual(choice.label, "Microsoft Edge")
        self.assertEqual(choice.channel, "msedge")
        self.assertIsNone(choice.executable)
        self.assertEqual(choice.process_name, "msedge.exe")

    def test_chrome_found_and_used_through_its_channel(self) -> None:
        self.touch("pf/Google/Chrome/Application/chrome.exe")

        choice = browser_choice.detect("chrome")

        assert choice is not None
        self.assertEqual(choice.engine, "chromium")
        self.assertEqual(choice.launch_options(), {"channel": "chrome"})

    def test_opera_has_no_channel_and_uses_its_executable(self) -> None:
        path = self.touch("lad/Programs/Opera/opera.exe")

        choice = browser_choice.detect("opera")

        assert choice is not None
        self.assertIsNone(choice.channel)
        self.assertEqual(choice.executable, path)
        self.assertEqual(choice.launch_options(), {"executable_path": str(path)})
        self.assertEqual(choice.process_name, "opera.exe")


class PreferenceTests(TempDirsTestCase):
    """Ordre d'essai et repli quand la préférence est absente."""

    def test_default_order(self) -> None:
        self.assertEqual(
            browser_choice.preference_order("auto"), browser_choice.DEFAULT_ORDER
        )
        self.assertEqual(
            browser_choice.preference_order(None), browser_choice.DEFAULT_ORDER
        )

    def test_preference_comes_first_then_the_rest(self) -> None:
        order = browser_choice.preference_order("chrome")

        self.assertEqual(order[0], "chrome")
        self.assertEqual(set(order), set(browser_choice.DEFAULT_ORDER))
        self.assertEqual(len(order), len(browser_choice.DEFAULT_ORDER))

    def test_unknown_preference_falls_back_to_default_order(self) -> None:
        self.assertEqual(
            browser_choice.preference_order("khtml"), browser_choice.DEFAULT_ORDER
        )

    def test_available_follows_the_default_order(self) -> None:
        self.touch("pf/Google/Chrome/Application/chrome.exe")
        self.touch("pf86/Microsoft/Edge/Application/msedge.exe")

        with mock.patch.object(browser_choice, "default_browser_key", return_value=None):
            keys = [choice.key for choice in browser_choice.available()]

        self.assertEqual(keys, ["msedge", "chrome"])

    def test_missing_preferred_browser_leaves_the_others(self) -> None:
        self.touch("pf/Google/Chrome/Application/chrome.exe")

        keys = [choice.key for choice in browser_choice.available(preference="opera")]

        self.assertEqual(keys, ["chrome"])

    def test_describe_lists_labels_and_handles_empty(self) -> None:
        self.touch("pf/Google/Chrome/Application/chrome.exe")
        choices = browser_choice.available()

        self.assertEqual(browser_choice.describe(choices), "Google Chrome")
        self.assertEqual(browser_choice.describe([]), "aucun navigateur disponible")
        self.assertTrue(browser_choice.missing_hint())


class PlaywrightBuildTests(TempDirsTestCase):
    """Chromium et Firefox ne comptent que via le build Playwright."""

    def fake_playwright(self, chromium: str = "", firefox: str = "") -> object:
        return SimpleNamespace(
            chromium=SimpleNamespace(executable_path=chromium),
            firefox=SimpleNamespace(executable_path=firefox),
        )

    def build(self, relative: str) -> str:
        return str(self.touch(relative))

    def test_without_build_nothing_is_detected(self) -> None:
        # Chemins annoncés par Playwright mais builds non installés.
        playwright = self.fake_playwright(
            str(self.root / "missing" / "chrome.exe"),
            str(self.root / "missing" / "firefox.exe"),
        )

        self.assertIsNone(browser_choice.detect("chromium", playwright))
        self.assertIsNone(browser_choice.detect("firefox", playwright))

    def test_installed_builds_are_detected(self) -> None:
        chrome = self.build("ms-playwright/chromium-1/chrome-win/chrome.exe")
        firefox = self.build("ms-playwright/firefox-1/firefox/firefox.exe")
        playwright = self.fake_playwright(chrome, firefox)

        chromium = browser_choice.detect("chromium", playwright)
        firefox_choice = browser_choice.detect("firefox", playwright)

        assert chromium is not None and firefox_choice is not None
        self.assertEqual(chromium.engine, "chromium")
        self.assertEqual(chromium.executable, Path(chrome))
        self.assertEqual(firefox_choice.engine, "firefox")
        self.assertEqual(firefox_choice.executable, Path(firefox))
        self.assertEqual(firefox_choice.process_name, "firefox.exe")
        self.assertEqual(
            firefox_choice.launch_options(), {"executable_path": firefox}
        )

    def test_playwright_builds_come_last(self) -> None:
        chrome = self.build("ms-playwright/chromium-1/chrome-win/chrome.exe")
        playwright = self.fake_playwright(chrome)

        with mock.patch.object(browser_choice, "default_browser_key", return_value=None):
            keys = [choice.key for choice in browser_choice.available(playwright)]

        self.assertEqual(keys, ["chromium"])


class DefaultBrowserTests(TempDirsTestCase):
    """Le navigateur par défaut de Windows (celui de l'interface) passe devant."""

    def setUp(self) -> None:
        super().setUp()
        self.touch("pf/Google/Chrome/Application/chrome.exe")
        self.touch("pf86/Microsoft/Edge/Application/msedge.exe")

    def test_prog_id_mapping(self) -> None:
        self.assertEqual(browser_choice.key_from_prog_id("MSEdgeHTM"), "msedge")
        self.assertEqual(browser_choice.key_from_prog_id("ChromeHTML"), "chrome")
        self.assertEqual(browser_choice.key_from_prog_id("OperaStable"), "opera")
        # Firefox ajoute un suffixe au ProgId.
        self.assertEqual(
            browser_choice.key_from_prog_id("FirefoxURL-308046B0AF4A39CB"), "firefox"
        )
        for unknown in ("BraveHTML", "VivaldiHTM", "", None):
            self.assertIsNone(browser_choice.key_from_prog_id(unknown))

    def test_default_browser_comes_first(self) -> None:
        with mock.patch.object(browser_choice, "default_browser_key", return_value="chrome"):
            keys = [choice.key for choice in browser_choice.available()]

        self.assertEqual(keys, ["chrome", "msedge"])

    def test_explicit_preference_wins_over_the_default(self) -> None:
        with mock.patch.object(browser_choice, "default_browser_key", return_value="chrome"):
            keys = [
                choice.key for choice in browser_choice.available(preference="msedge")
            ]

        self.assertEqual(keys, ["msedge", "chrome"])

    def test_unusable_default_falls_back_to_the_others(self) -> None:
        # Opera choisi dans Windows mais absent de ce poste.
        with mock.patch.object(browser_choice, "default_browser_key", return_value="opera"):
            keys = [choice.key for choice in browser_choice.available()]

        self.assertEqual(keys, ["msedge", "chrome"])

    def test_default_browser_label(self) -> None:
        with mock.patch.object(browser_choice, "default_browser_key", return_value="msedge"):
            self.assertEqual(
                browser_choice.default_browser_label(), "Microsoft Edge"
            )
        with mock.patch.object(browser_choice, "default_browser_key", return_value=None):
            self.assertIsNone(browser_choice.default_browser_label())


if __name__ == "__main__":
    unittest.main()


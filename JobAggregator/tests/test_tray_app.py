"""Tests de l'icône de barre des tâches (sans lancer l'interface)."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tray_app

HAS_TRAY = all(
    importlib.util.find_spec(name) is not None for name in ("pystray", "PIL")
)


class TrayConfigTests(unittest.TestCase):
    def test_url_and_icon_exist(self) -> None:
        self.assertEqual(tray_app.URL, "http://127.0.0.1:8000/")
        self.assertTrue(tray_app.ICON_FILE.is_file())

    def test_pause_label_follows_tasks_state(self) -> None:
        with mock.patch.object(tray_app.scheduling, "paused", return_value=True):
            self.assertEqual(tray_app.pause_label(), "Reprendre les collectes")
        with mock.patch.object(tray_app.scheduling, "paused", return_value=False):
            self.assertEqual(
                tray_app.pause_label(), "Mettre les collectes en pause"
            )


@unittest.skipUnless(HAS_TRAY, "pystray/Pillow non installés")
class TrayIconTests(unittest.TestCase):
    def test_menu_contains_expected_actions(self) -> None:
        from PIL import Image

        with mock.patch.object(tray_app.scheduling, "paused", return_value=False):
            icon = tray_app.create_icon(Image.new("RGB", (16, 16)))
            menu = icon.menu
            self.assertIsNotNone(menu)
            if menu is None:  # pour les vérificateurs de type
                return
            items = list(menu)

        texts = [item.text for item in items]
        joined = " | ".join(texts)

        self.assertIn("Ouvrir les réglages", joined)
        self.assertIn("Mettre les collectes en pause", joined)
        self.assertIn("Quitter le serveur", joined)
        # Le premier élément est l'action par défaut (double-clic sur l'icône).
        self.assertTrue(items[0].default)


if __name__ == "__main__":
    unittest.main()

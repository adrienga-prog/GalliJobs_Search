"""Tests du lancement masqué des collectes planifiées.

Les tâches Windows démarrent ``Lancer_collecte_cachee.vbs`` : le script de
collecte garde sa console (sortie redirigée vers le journal) mais aucune
fenêtre ne s'affiche. Le processus python reste visible dans le Gestionnaire
des tâches.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

BASE_DIR = Path(__file__).resolve().parents[1]
LAUNCHER = BASE_DIR / "Lancer_collecte_cachee.vbs"
PLANNER = BASE_DIR / "Planifier_collecte.ps1"


class HiddenLauncherTests(unittest.TestCase):
    """Le lanceur VBS démarre le .bat avec une fenêtre cachée."""

    def test_launcher_runs_the_batch_hidden(self) -> None:
        self.assertTrue(LAUNCHER.is_file())
        content = LAUNCHER.read_text(encoding="ascii")
        self.assertIn('CreateObject("WScript.Shell")', content)
        self.assertIn("WScript.Arguments(0)", content)
        # 0 = fenêtre cachée ; False = wscript.exe rend la main tout de suite.
        self.assertIn(", 0, False", content)

    def test_launcher_is_ascii_with_crlf(self) -> None:
        raw = LAUNCHER.read_bytes()
        raw.decode("ascii")
        self.assertIn(b"\r\n", raw)
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))


class PlannerLauncherTests(unittest.TestCase):
    """Le planificateur pose une action masquée et garde le repli sur le .bat."""

    def test_planner_uses_the_hidden_launcher(self) -> None:
        content = PLANNER.read_text(encoding="utf-8")
        self.assertIn("Lancer_collecte_cachee.vbs", content)
        self.assertIn('New-ScheduledTaskAction -Execute "wscript.exe"', content)

    def test_planner_keeps_the_direct_batch_fallback(self) -> None:
        content = PLANNER.read_text(encoding="utf-8")
        # Création de la tâche par schtasks, puis action masquée si le lanceur
        # existe ; sans lanceur, la tâche lance le .bat directement.
        self.assertIn("schtasks /Create", content)
        self.assertIn("Action masquee non appliquee", content)

    def test_planner_is_crlf(self) -> None:
        raw = PLANNER.read_bytes()
        self.assertIn(b"\r\n", raw)
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))


if __name__ == "__main__":
    unittest.main()

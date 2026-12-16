"""Tests du diagnostic de planification (rapport sans appels système)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import diagnose_schedule as diagnostic


class DiagnoseScheduleReportTests(unittest.TestCase):
    @staticmethod
    def _status(**overrides) -> dict:
        task = {
            "name": "GalliJobs Search - archviz",
            "state": "Ready",
            "last_run": "2026-12-16T14:17:00",
            "next_run": "2026-12-16T20:17:00",
            "missed_runs": 0,
            "multiple_instances": "IgnoreNew",
            "start_when_available": False,
            "disallow_on_battery": True,
            "interval_hours": 6,
        }
        task.update(overrides)
        return {"checked": True, "applied": True, "tasks": [task]}

    def test_healthy_schedule_has_no_accumulation(self) -> None:
        report = diagnostic.format_report(
            self._status(),
            None,
            [],
            ["2026-12-16 14:17:02 | INFO | __main__ | === Début du profil archviz ==="],
        )

        self.assertIn("Verdict : ✅", report)
        self.assertIn("aucune exécution manquée", report)
        self.assertIn("Verrou de collecte : libre", report)
        self.assertIn("Derniers démarrages de profil", report)

    def test_problems_are_reported(self) -> None:
        report = diagnostic.format_report(
            self._status(
                missed_runs=3,
                multiple_instances="Queue",
                start_when_available=True,
            ),
            {
                "profile": "archviz",
                "pid": 123,
                "started_display": "16/12/2026 15:00:00",
            },
            [
                {"pid": 123, "started": "2026-12-16T15:00:00", "cmd": "main.py"},
                {"pid": 456, "started": "2026-12-16T15:01:00", "cmd": "main.py"},
            ],
            [],
        )

        self.assertIn("Verdict : ⚠️", report)
        self.assertIn("3 déclenchement(s) manqué(s)", report)
        self.assertIn("Queue", report)
        self.assertIn("rattrapage", report)
        self.assertIn("2 processus main.py", report)
        self.assertIn("PID 123 (actif)", report)
        self.assertIn("PID 456 (en attente)", report)

    def test_unavailable_scheduler_is_reported(self) -> None:
        report = diagnostic.format_report(
            {"checked": False, "tasks": []}, None, [], []
        )

        self.assertIn("Planificateur Windows indisponible", report)


if __name__ == "__main__":
    unittest.main()

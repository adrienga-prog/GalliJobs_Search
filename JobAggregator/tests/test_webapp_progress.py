"""Tests de l'état de collecte exposé par l'interface (étape en cours)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_summary
import webapp


class RunSummariesTests(unittest.TestCase):
    """Le panneau expose un résumé par profil pour une collecte en série."""

    def test_status_lists_one_summary_per_profile_in_batch_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            run_state = {
                "process": None,
                "handle": None,
                "profile": "archviz",
                "profiles": ["archviz", "jeu-video"],
                "started_at": 1.0,
                "finished_at": 2.0,
                "returncode": 0,
                "dismissed": False,
                "queue": [],
                "queue_total": 2,
            }
            with mock.patch.object(
                run_summary, "SUMMARY_FILE", base / "run_summary.json"
            ), mock.patch.object(
                run_summary, "SUMMARIES_FILE", base / "run_summaries.json"
            ), mock.patch.object(
                webapp, "RUN_PROGRESS", base / "progress.json"
            ), mock.patch.dict(webapp.RUN, run_state):
                run_summary.write("jeu-video", {"offers_found": 120})
                run_summary.write("archviz", {"offers_found": 565})
                status = webapp._status_locked()

        self.assertEqual(
            [item["profile"] for item in status["summaries"]],
            ["archviz", "jeu-video"],
        )
        self.assertEqual(status["summaries"][0]["offers_found"], 565)
        self.assertEqual(status["summary"]["profile"], "archviz")

    def test_external_status_only_shows_the_summary_of_this_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.object(
                run_summary, "SUMMARY_FILE", base / "run_summary.json"
            ), mock.patch.object(
                run_summary, "SUMMARIES_FILE", base / "run_summaries.json"
            ), mock.patch.object(webapp, "RUN_PROGRESS", base / "progress.json"):
                previous = run_summary.write("archviz", {"offers_found": 3})
                assert previous is not None
                snapshot = {
                    "profile": "archviz",
                    "running": False,
                    "started_at": float(previous["finished_at"]) + 10,
                    "finished_at": float(previous["finished_at"]) + 20,
                    "returncode": 0,
                }
                self.assertEqual(webapp._external_status(snapshot)["summaries"], [])

                current = run_summary.write("archviz", {"offers_found": 9})
                assert current is not None
                snapshot["started_at"] = float(current["finished_at"]) - 1
                snapshot["finished_at"] = float(current["finished_at"]) + 5
                summaries = webapp._external_status(snapshot)["summaries"]
                self.assertEqual(len(summaries), 1)
                self.assertEqual(summaries[0]["offers_found"], 9)


class RunProgressTests(unittest.TestCase):
    @staticmethod
    def _progress_file(directory: str) -> Path:
        return Path(directory) / "webapp_progress.json"

    def test_read_valid_progress(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._progress_file(tmp)
            path.write_text(
                json.dumps(
                    {"step": 2, "total": 8, "label": "Filtrage", "done": False}
                ),
                encoding="utf-8",
            )
            with mock.patch.object(webapp, "RUN_PROGRESS", path):
                progress = webapp._read_progress()

        self.assertIsNotNone(progress)
        assert progress is not None
        self.assertEqual(progress["step"], 2)
        self.assertEqual(progress["total"], 8)
        self.assertFalse(progress["done"])

    def test_invalid_progress_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._progress_file(tmp)
            path.write_text("{ pas du json", encoding="utf-8")
            with mock.patch.object(webapp, "RUN_PROGRESS", path):
                self.assertIsNone(webapp._read_progress())

            path.write_text(json.dumps({"step": 1, "total": 0}), encoding="utf-8")
            with mock.patch.object(webapp, "RUN_PROGRESS", path):
                self.assertIsNone(webapp._read_progress())

    def test_status_exposes_progress_without_discord_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._progress_file(tmp)
            path.write_text(
                json.dumps(
                    {"step": 1, "total": 8, "label": "Collecte", "done": False}
                ),
                encoding="utf-8",
            )
            with mock.patch.object(webapp, "RUN_PROGRESS", path):
                status = webapp.run_status()

        self.assertIn("progress", status)
        self.assertNotIn("discord", status)
        self.assertEqual(status["progress"]["label"], "Collecte")


class ManualRunScheduleTests(unittest.TestCase):
    """Une collecte manuelle remet à zéro le chrono des profils lancés."""

    def test_single_profile_resets_its_own_chrono(self) -> None:
        with mock.patch.object(
            webapp.profiles, "slugify", side_effect=lambda value: value
        ), mock.patch.object(
            webapp.profiles, "list_profiles", return_value=["archviz"]
        ), mock.patch.object(
            webapp.profiles, "is_profile_enabled", return_value=True
        ), mock.patch.object(
            webapp, "_ensure_collection_free"
        ), mock.patch.object(
            webapp.run_summary, "clear_all"
        ), mock.patch.object(
            webapp, "_spawn_run_locked"
        ), mock.patch.object(
            webapp, "_status_locked", return_value={"running": True}
        ), mock.patch.object(
            webapp, "_reset_manual_schedule"
        ) as reset:
            webapp.start_run("archviz")

        reset.assert_called_once_with(["archviz"])

    def test_run_all_resets_every_profile_of_the_batch(self) -> None:
        with mock.patch.object(
            webapp.profiles,
            "enabled_profiles",
            return_value=["archviz", "jeu-video", "drone"],
        ), mock.patch.object(
            webapp, "_ensure_collection_free"
        ), mock.patch.object(
            webapp.run_summary, "clear_all"
        ), mock.patch.object(
            webapp, "_spawn_run_locked"
        ), mock.patch.object(
            webapp, "_status_locked", return_value={"running": True}
        ), mock.patch.object(
            webapp, "_reset_manual_schedule"
        ) as reset:
            webapp.start_run_all()

        reset.assert_called_once_with(["archviz", "jeu-video", "drone"])


class LogTailEncodingTests(unittest.TestCase):
    """Le panneau doit lire aussi les anciens logs cp1252 des .bat planifiés."""

    def test_utf8_log(self) -> None:
        text = "Début du profil ménage\nEmployé de ménage\n"
        self.assertEqual(webapp._decode_log_bytes(text.encode("utf-8")), text)

    def test_cp1252_log(self) -> None:
        text = "Début du profil ménage\nEmployé de ménage\n"
        self.assertEqual(webapp._decode_log_bytes(text.encode("cp1252")), text)

    def test_tail_reads_cp1252_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "collecte_menage.log"
            path.write_bytes("Après déduplication : 95 offres\n".encode("cp1252"))
            self.assertEqual(
                webapp._tail(path), ["Après déduplication : 95 offres"]
            )

    def test_mixed_cp1252_and_utf8_log(self) -> None:
        old_line = "Ancien passage : ménage".encode("cp1252")
        new_line = "Nouveau passage : ménage".encode("utf-8")
        decoded = webapp._decode_log_bytes(old_line + b"\n" + new_line)
        self.assertEqual(
            decoded,
            "Ancien passage : ménage\nNouveau passage : ménage",
        )

    def test_utf8_log_cut_in_the_middle_of_a_character(self) -> None:
        text = "Début du profil ménage\n"
        data = text.encode("utf-8")
        # Simule un seek qui commence au milieu du « é » initial.
        self.assertIn("profil ménage", webapp._decode_log_bytes(data[1:]))


if __name__ == "__main__":
    unittest.main()

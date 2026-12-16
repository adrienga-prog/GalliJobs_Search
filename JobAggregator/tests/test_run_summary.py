"""Tests du résumé de fin de collecte."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_summary


class RunSummaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.path = base / "run_summary.json"
        self.summaries_path = base / "run_summaries.json"
        self.patches = [
            mock.patch.object(run_summary, "SUMMARY_FILE", self.path),
            mock.patch.object(run_summary, "SUMMARIES_FILE", self.summaries_path),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self._tmp.cleanup()

    def test_write_read_and_clear(self) -> None:
        written = run_summary.write(
            "menage",
            {
                "offers_found": 53,
                "already_seen": 12,
                "discord_sent": 1,
            },
        )

        self.assertIsNotNone(written)
        data = run_summary.read()
        self.assertIsNotNone(data)
        assert data is not None
        self.assertEqual(data["profile"], "menage")
        self.assertEqual(data["offers_found"], 53)
        self.assertEqual(data["already_seen"], 12)
        self.assertEqual(data["discord_sent"], 1)

        run_summary.clear()
        self.assertIsNone(run_summary.read())

    def test_missing_summary_returns_none(self) -> None:
        self.assertIsNone(run_summary.read())

    def test_each_profile_keeps_its_own_summary(self) -> None:
        run_summary.write("archviz", {"offers_found": 565, "new_offers": 7})
        run_summary.write("jeu-video", {"offers_found": 120, "new_offers": 3})

        # Le résumé courant est le dernier écrit, l'historique garde les deux.
        current = run_summary.read()
        assert current is not None
        self.assertEqual(current["profile"], "jeu-video")

        summaries = run_summary.read_all(["archviz", "jeu-video"])
        self.assertEqual(
            [item["profile"] for item in summaries], ["archviz", "jeu-video"]
        )
        self.assertEqual(summaries[0]["offers_found"], 565)
        self.assertEqual(summaries[1]["new_offers"], 3)

    def test_read_all_follows_the_requested_batch(self) -> None:
        run_summary.write("archviz", {"offers_found": 10})
        run_summary.write("menage", {"offers_found": 5})

        self.assertEqual(len(run_summary.read_all(["archviz", "jeu-video"])), 1)
        self.assertEqual(run_summary.read_all(["inconnu"]), [])
        self.assertEqual(run_summary.read_all([]), [])
        self.assertEqual(len(run_summary.read_all()), 2)

    def test_read_all_falls_back_to_the_single_summary(self) -> None:
        run_summary.write("archviz", {"offers_found": 42})
        self.summaries_path.unlink()

        self.assertEqual(len(run_summary.read_all(["archviz"])), 1)
        self.assertEqual(run_summary.read_all(["autre"]), [])

    def test_clear_keeps_profile_history_but_clear_all_removes_it(self) -> None:
        run_summary.write("archviz", {"offers_found": 10})
        run_summary.write("menage", {"offers_found": 5})

        run_summary.clear()
        self.assertIsNone(run_summary.read())
        self.assertEqual(len(run_summary.read_all()), 2)

        run_summary.clear_all()
        self.assertEqual(run_summary.read_all(), [])
        self.assertFalse(self.summaries_path.exists())


if __name__ == "__main__":
    unittest.main()

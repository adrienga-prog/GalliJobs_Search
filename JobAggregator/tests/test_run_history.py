"""Tests du journal des collectes (statistiques du panneau « Historique »)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_history


def day_of(item: dict) -> str:
    """Jour local d'une entrée, pour comparer avec le filtre « aujourd'hui »."""
    return datetime.fromtimestamp(float(item["finished_at"])).strftime("%Y-%m-%d")


class RunHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "run_history.jsonl"
        self.patch = mock.patch.object(run_history, "HISTORY_FILE", self.path)
        self.patch.start()

    def tearDown(self) -> None:
        self.patch.stop()
        self._tmp.cleanup()

    def _write(self, rows: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def test_missing_journal_is_empty(self) -> None:
        self.assertEqual(run_history.entries(), [])
        stats = run_history.summarize("archviz")
        self.assertEqual(stats["collections"], 0)
        self.assertEqual(stats["discord_sent"], 0)
        self.assertIsNone(stats["last"])

    def test_record_appends_one_line_per_collection(self) -> None:
        first = run_history.record("archviz", {"new_offers": 3, "discord_sent": 2})
        second = run_history.record(
            "archviz", {"new_offers": 4, "discord_sent": 1, "discord_failed": 1}
        )
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        assert second is not None

        self.assertEqual(len(self.path.read_text(encoding="utf-8").splitlines()), 2)
        stats = run_history.summarize("archviz", today=day_of(second))
        self.assertEqual(stats["collections"], 2)
        self.assertEqual(stats["collections_today"], 2)
        self.assertEqual(stats["discord_sent"], 3)
        self.assertEqual(stats["discord_sent_today"], 3)
        self.assertEqual(stats["discord_failed"], 1)
        self.assertEqual(stats["new_offers"], 7)
        self.assertEqual(stats["new_offers_today"], 7)
        self.assertEqual(stats["last"]["profile"], "archviz")
        self.assertEqual(stats["last"]["new_offers"], 4)
        self.assertEqual(stats["last"]["discord_sent"], 1)
        self.assertTrue(stats["last"]["finished_display"])


    def test_only_the_requested_day_counts_as_today(self) -> None:
        now = datetime.now()
        yesterday = now - timedelta(days=1)
        self._write(
            [
                {
                    "profile": "archviz",
                    "finished_at": yesterday.timestamp(),
                    "finished_display": yesterday.strftime("%d/%m/%Y %H:%M:%S"),
                    "new_offers": 10,
                    "discord_sent": 8,
                },
                {
                    "profile": "archviz",
                    "finished_at": now.timestamp(),
                    "finished_display": now.strftime("%d/%m/%Y %H:%M:%S"),
                    "new_offers": 2,
                    "discord_sent": 1,
                },
            ]
        )

        stats = run_history.summarize("archviz", today=now.strftime("%Y-%m-%d"))
        self.assertEqual(stats["collections"], 2)
        self.assertEqual(stats["collections_today"], 1)
        self.assertEqual(stats["new_offers"], 12)
        self.assertEqual(stats["new_offers_today"], 2)
        self.assertEqual(stats["discord_sent"], 9)
        self.assertEqual(stats["discord_sent_today"], 1)
        self.assertEqual(stats["last"]["new_offers"], 2)

    def test_summarize_filters_one_profile(self) -> None:
        run_history.record("archviz", {"discord_sent": 2})
        run_history.record("menage", {"discord_sent": 5})

        self.assertEqual(run_history.summarize("archviz")["collections"], 1)
        self.assertEqual(run_history.summarize("archviz")["discord_sent"], 2)
        self.assertEqual(run_history.summarize(" ARCHVIZ ")["discord_sent"], 2)
        self.assertEqual(run_history.summarize("inconnu")["collections"], 0)
        self.assertEqual(run_history.summarize()["collections"], 2)
        self.assertEqual(run_history.summarize()["discord_sent"], 7)

    def test_illisible_line_does_not_break_the_journal(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            "{pas du json}\n"
            + json.dumps(
                {"profile": "archviz", "finished_at": 1, "discord_sent": 2}
            )
            + "\n",
            encoding="utf-8",
        )

        self.assertEqual(len(run_history.entries()), 1)
        stats = run_history.summarize("archviz")
        self.assertEqual(stats["collections"], 1)
        self.assertEqual(stats["discord_sent"], 2)
        # Entrée de 1970 : jamais comptée comme « aujourd'hui ».
        self.assertEqual(stats["collections_today"], 0)

    def test_summarize_items_accepts_a_run_summary_payload(self) -> None:
        now = datetime.now()
        payload = {
            "profile": "archviz",
            "finished_at": now.timestamp(),
            "finished_display": now.strftime("%d/%m/%Y %H:%M:%S"),
            "new_offers": 26,
            "discord_sent": 4,
            "discord_failed": 1,
        }

        stats = run_history.summarize_items([payload], today=now.strftime("%Y-%m-%d"))
        self.assertEqual(stats["collections"], 1)
        self.assertEqual(stats["collections_today"], 1)
        self.assertEqual(stats["new_offers_today"], 26)
        self.assertEqual(stats["last"]["finished_display"], payload["finished_display"])
        self.assertEqual(stats["last"]["profile"], "archviz")

    def test_record_never_raises_when_the_journal_cannot_be_written(self) -> None:
        blocker = Path(self._tmp.name) / "bloc"
        blocker.write_text("fichier", encoding="utf-8")
        with mock.patch.object(
            run_history, "HISTORY_FILE", blocker / "run_history.jsonl"
        ):
            self.assertIsNone(run_history.record("archviz", {"discord_sent": 1}))

        self.assertEqual(run_history.entries(), [])


if __name__ == "__main__":
    unittest.main()

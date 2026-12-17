"""Tests des compteurs du panneau « Historique » de l'interface.

Couvre la lecture de jobs_seen.json (offres déjà vues, nouvelles du jour) et
le bloc ``history`` de /api/status (envois Discord et collectes effectuées).
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import run_history
import run_summary
import webapp


def write_seen(path: Path, entries: dict) -> None:
    """Écrit un jobs_seen.json minimal au format de seen.py."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"version": 1, "jobs": entries}, ensure_ascii=False),
        encoding="utf-8",
    )


class SeenStatsTests(unittest.TestCase):
    def test_counts_total_and_offers_discovered_today(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jobs_seen.json"
            today = datetime.now().strftime("%Y-%m-%d")
            yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
            write_seen(
                path,
                {
                    "a": {"first_seen": today, "last_seen": today},
                    "b": {"first_seen": today, "last_seen": today},
                    # Connue hier, revue aujourd'hui : pas une nouveauté du jour.
                    "c": {"first_seen": yesterday, "last_seen": today},
                },
            )
            with mock.patch.object(config, "JOBS_SEEN_JSON", path):
                stats = webapp._seen_stats()
                self.assertEqual(stats, {"total": 3, "today": 2})
                self.assertEqual(webapp._seen_count(), 3)

    def test_missing_or_illisible_registry_counts_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jobs_seen.json"
            with mock.patch.object(config, "JOBS_SEEN_JSON", path):
                self.assertEqual(webapp._seen_stats(), {"total": 0, "today": 0})

            path.write_text("{pas du json}", encoding="utf-8")
            with mock.patch.object(config, "JOBS_SEEN_JSON", path):
                self.assertEqual(webapp._seen_stats(), {"total": 0, "today": 0})



class HistoryPayloadTests(unittest.TestCase):
    def test_journal_feeds_the_counters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            history = Path(tmp) / "run_history.jsonl"
            with mock.patch.object(run_history, "HISTORY_FILE", history):
                run_history.record("archviz", {"new_offers": 5, "discord_sent": 3})
                run_history.record("menage", {"new_offers": 9, "discord_sent": 9})
                payload = webapp._history_payload("archviz")

        self.assertEqual(payload["collections"], 1)
        self.assertEqual(payload["discord_sent"], 3)
        self.assertEqual(payload["last"]["profile"], "archviz")
        self.assertEqual(payload["last"]["discord_sent"], 3)

    def test_last_summary_is_used_before_the_journal_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.object(
                run_history, "HISTORY_FILE", base / "run_history.jsonl"
            ), mock.patch.object(
                run_summary, "SUMMARY_FILE", base / "run_summary.json"
            ), mock.patch.object(
                run_summary, "SUMMARIES_FILE", base / "run_summaries.json"
            ):
                run_summary.write("archviz", {"new_offers": 26, "discord_sent": 7})
                payload = webapp._history_payload("archviz")
                other = webapp._history_payload("menage")

        self.assertEqual(payload["collections"], 1)
        self.assertEqual(payload["discord_sent"], 7)
        self.assertEqual(payload["last"]["profile"], "archviz")
        self.assertEqual(payload["last"]["new_offers"], 26)
        self.assertEqual(other["collections"], 0)
        self.assertIsNone(other["last"])

    def test_status_payload_exposes_the_history_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            seen = base / "jobs_seen.json"
            today = datetime.now().strftime("%Y-%m-%d")
            write_seen(seen, {"a": {"first_seen": today, "last_seen": today}})
            with mock.patch.object(config, "JOBS_SEEN_JSON", seen), mock.patch.object(
                config, "JOBS_RAW_CSV", base / "jobs_raw.csv"
            ), mock.patch.object(
                config, "JOBS_DEDUPED_CSV", base / "jobs_deduped.csv"
            ), mock.patch.object(
                config, "JOBS_FILTERED_CSV", base / "jobs_filtered.csv"
            ), mock.patch.object(
                config, "DISCORD_WEBHOOK_FILE", base / "discord_webhook.txt"
            ), mock.patch.object(
                config, "APEC_COOKIE_FILE", base / "apec_cookie.txt"
            ), mock.patch.object(
                config, "SETTINGS_FILE", base / "settings.json"
            ), mock.patch.object(
                webapp, "STATE", {"profile": "archviz"}
            ), mock.patch.object(
                run_history, "HISTORY_FILE", base / "run_history.jsonl"
            ), mock.patch.object(
                run_summary, "SUMMARY_FILE", base / "run_summary.json"
            ), mock.patch.object(
                run_summary, "SUMMARIES_FILE", base / "run_summaries.json"
            ):
                run_history.record("archviz", {"new_offers": 2, "discord_sent": 1})
                payload = webapp.status_payload()

        self.assertEqual(payload["seen_count"], 1)
        self.assertEqual(payload["seen_today"], 1)
        self.assertEqual(payload["history"]["collections"], 1)
        self.assertEqual(payload["history"]["collections_today"], 1)
        self.assertEqual(payload["history"]["discord_sent"], 1)
        self.assertEqual(payload["history"]["last"]["profile"], "archviz")


if __name__ == "__main__":
    unittest.main()

"""Tests du journal d'activité par profil (sans réseau)."""

from __future__ import annotations

import logging
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import activity
import config


class ActivityJournalTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.profiles_dir = Path(self._tmp.name) / "profiles"
        self.patches = [
            mock.patch.object(config, "PROFILES_DIR", self.profiles_dir),
            mock.patch.object(config, "PROFILE_NAME", "menage"),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self._tmp.cleanup()

    def test_info_level_uses_green_label(self) -> None:
        entry = activity.record(
            "INFO",
            "seen",
            "Nouvelle annonce : 3D Artist — Studio Test",
            profile="menage",
        )
        self.assertIsNotNone(entry)
        assert entry is not None
        self.assertEqual(entry["level"], "INFO")
        self.assertEqual(entry["level_label"], "info")
        loaded = activity.load("menage")
        self.assertEqual(loaded[0]["level_label"], "info")

    def test_record_load_is_per_profile_and_newest_first(self) -> None:
        activity.record(
            "WARNING",
            "custom_sources",
            "APEC : accès refusé (HTTP 403, protection DataDome).\n"
            "Le cookie a expiré.",
            profile="menage",
        )
        activity.record(
            "ERROR",
            "discord_sender",
            "Discord : envoi impossible.",
            profile="menage",
        )
        activity.record(
            "CRITICAL",
            "pipeline",
            "Exception non gérée",
            profile="autre",
        )

        entries = activity.load("menage", limit=10)

        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["level"], "ERROR")
        self.assertEqual(entries[1]["category"], "APEC")
        self.assertIn("DataDome", entries[1]["summary"])
        self.assertIn("cookie a expiré", entries[1]["details"])
        self.assertEqual(len(activity.load("autre", limit=10)), 1)
        self.assertEqual(activity.load("vide", limit=10), [])

    def test_clear_removes_only_current_profile(self) -> None:
        activity.record("WARNING", "apec", "APEC indisponible", profile="menage")
        activity.record("WARNING", "apec", "APEC indisponible", profile="autre")

        deleted = activity.clear("menage")

        self.assertEqual(deleted, 1)
        self.assertEqual(activity.load("menage"), [])
        self.assertEqual(len(activity.load("autre")), 1)

    def test_clear_all_removes_every_profile_journal(self) -> None:
        activity.record("WARNING", "apec", "APEC indisponible", profile="menage")
        activity.record("WARNING", "apec", "APEC indisponible", profile="autre")

        deleted, profiles_cleared = activity.clear_all()

        self.assertEqual(deleted, 2)
        self.assertEqual(profiles_cleared, 2)
        self.assertEqual(activity.load("menage"), [])
        self.assertEqual(activity.load("autre"), [])

    def test_handler_records_warning_and_ignores_routine_messages(self) -> None:
        handler = activity.ActivityHandler("menage")
        logger = logging.getLogger("test.activity.handler")
        logger.handlers = [handler]
        logger.propagate = False
        logger.setLevel(logging.DEBUG)
        try:
            logger.warning("APEC : DataDome bloque aussi la fenêtre Edge.")
            logger.warning(
                "Aucune offre à exporter : C:\\GalliJobs_Search\\jobs_raw.csv n'a pas été modifié."
            )
            logger.info("Information non enregistrée.")
        finally:
            logger.handlers = []
            handler.close()

        entries = activity.load("menage")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["category"], "APEC")
        self.assertIn("DataDome", entries[0]["details"])

    def test_summary_is_one_line_and_details_are_kept(self) -> None:
        activity.record(
            "ERROR",
            "custom_sources",
            "Première ligne très longue\nDeuxième ligne avec le détail.",
            profile="menage",
        )

        entry = activity.load("menage")[0]

        self.assertNotIn("\n", entry["summary"])
        self.assertIn("Deuxième ligne", entry["details"])

    def test_handler_ignores_raw_jobspy_rate_limit_errors(self) -> None:
        handler = activity.ActivityHandler("menage")
        jobspy_logger = logging.getLogger("jobspy.linkedin")
        collector_logger = logging.getLogger("test.collector.rate-limit")
        jobspy_logger.handlers = [handler]
        jobspy_logger.propagate = False
        jobspy_logger.setLevel(logging.DEBUG)
        collector_logger.handlers = [handler]
        collector_logger.propagate = False
        collector_logger.setLevel(logging.DEBUG)
        try:
            jobspy_logger.error(
                "response status code 429 (blocked: use a proxy)"
            )
            collector_logger.warning(
                "LinkedIn : requêtes limitées (429). Les recherches suivantes "
                "de ce site sont ignorées pour ce passage."
            )
        finally:
            jobspy_logger.handlers = []
            collector_logger.handlers = []
            handler.close()

        entries = activity.load("menage")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["category"], "LinkedIn")
        self.assertIn("requêtes limitées", entries[0]["summary"])

    def test_handler_ignores_raw_jobspy_detail_timeouts(self) -> None:
        handler = activity.ActivityHandler("menage")
        jobspy_logger = logging.getLogger("jobspy.hellowork")
        collector_logger = logging.getLogger("test.collector.timeout")
        jobspy_logger.handlers = [handler]
        jobspy_logger.propagate = False
        jobspy_logger.setLevel(logging.DEBUG)
        collector_logger.handlers = [handler]
        collector_logger.propagate = False
        collector_logger.setLevel(logging.DEBUG)
        try:
            jobspy_logger.warning(
                "job 70762294: Failed to perform, curl: (28) Operation timed "
                "out after 15012 milliseconds with 0 bytes received."
            )
            collector_logger.warning(
                "HelloWork : fiches non téléchargées (délai dépassé). "
                "La collecte continue avec les autres offres."
            )
        finally:
            jobspy_logger.handlers = []
            collector_logger.handlers = []
            handler.close()

        entries = activity.load("menage")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["category"], "HelloWork")
        self.assertIn("fiches non téléchargées", entries[0]["summary"])

    def test_timeout_filter_keeps_collector_summary(self) -> None:
        timeout_filter = activity.JobspyDetailTimeoutFilter()
        jobspy_record = logging.LogRecord(
            "jobspy.hellowork",
            logging.WARNING,
            __file__,
            1,
            "job 1: Failed to perform, curl: (28) Operation timed out",
            None,
            None,
        )
        collector_record = logging.LogRecord(
            "collector",
            logging.WARNING,
            __file__,
            1,
            "HelloWork : fiches non téléchargées (délai dépassé).",
            None,
            None,
        )

        self.assertFalse(timeout_filter.filter(jobspy_record))
        self.assertTrue(timeout_filter.filter(collector_record))

    def test_journal_is_capped(self) -> None:
        with mock.patch.object(activity, "MAX_ENTRIES", 2):
            for index in range(4):
                activity.record(
                    "WARNING",
                    "apec",
                    f"Entrée {index}",
                    profile="menage",
                )

        entries = activity.load("menage", limit=10)

        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["summary"], "Entrée 3")
        self.assertEqual(entries[1]["summary"], "Entrée 2")


if __name__ == "__main__":
    unittest.main()

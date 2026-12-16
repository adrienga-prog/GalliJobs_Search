"""Tests de la sonde LinkedIn (tentatives HTTP, 429, délais) — sans réseau."""

from __future__ import annotations

import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import linkedin_probe


class LinkedinProbeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "linkedin_probe.jsonl"
        self.patches = [
            mock.patch.object(linkedin_probe, "PROBE_FILE", self.path),
            mock.patch.dict(os.environ, {"GALLIJOBS_LINKEDIN_PROBE": "1"}),
        ]
        for patch in self.patches:
            patch.start()
        linkedin_probe.begin_run("archviz")
        self.http_logger = logging.getLogger("urllib3.connectionpool")

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self._tmp.cleanup()

    @staticmethod
    def _get(start: int, status: int) -> str:
        return (
            'https://www.linkedin.com:443 "GET /jobs-guest/jobs/api/'
            f'seeMoreJobPostings/search?keywords=Archviz&start={start} '
            f'HTTP/1.1" {status} 3586'
        )

    def test_query_measures_http_attempts_and_first_429(self) -> None:
        tracker = linkedin_probe.start_query("Archviz")
        self.assertIsNotNone(tracker)
        assert tracker is not None
        self.http_logger.debug(self._get(0, 200))
        self.http_logger.debug(self._get(10, 200))
        self.http_logger.debug(self._get(20, 429))

        record = tracker.finish(offers=20, blocked=True)

        assert record is not None
        self.assertEqual(record["query_index"], 1)
        self.assertEqual(record["http_requests"], 3)
        self.assertEqual(record["http_statuses"], [200, 200, 429])
        self.assertEqual(record["first_429_attempt"], 3)
        self.assertTrue(record["blocked"])
        self.assertEqual(record["offers"], 20)
        self.assertEqual(record["since_run_start_s"], 0.0)
        self.assertEqual(len(record["inter_http_s"]), 2)

        lines = self.path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)

    def test_query_index_and_interval_between_queries(self) -> None:
        first = linkedin_probe.start_query("Archviz")
        assert first is not None
        self.http_logger.debug(self._get(0, 200))
        first.finish(offers=10, blocked=False)

        second = linkedin_probe.start_query("3ds Max")
        assert second is not None
        record = second.finish(offers=0, blocked=False)

        assert record is not None
        self.assertEqual(record["query_index"], 2)
        self.assertEqual(record["http_requests"], 0)
        self.assertIsNone(record["first_429_attempt"])
        self.assertFalse(record["blocked"])
        self.assertIsNotNone(record["since_previous_query_s"])
        self.assertGreaterEqual(record["since_previous_query_s"], 0)

    def test_probe_can_be_disabled_by_environment(self) -> None:
        with mock.patch.dict(os.environ, {"GALLIJOBS_LINKEDIN_PROBE": "0"}):
            self.assertFalse(linkedin_probe.enabled())
            self.assertIsNone(linkedin_probe.start_query("Archviz"))

    def test_finish_is_idempotent(self) -> None:
        tracker = linkedin_probe.start_query("Archviz")
        assert tracker is not None
        self.assertIsNotNone(tracker.finish(offers=0))
        self.assertIsNone(tracker.finish(offers=0))
        self.assertEqual(len(self.path.read_text(encoding="utf-8").splitlines()), 1)


if __name__ == "__main__":
    unittest.main()

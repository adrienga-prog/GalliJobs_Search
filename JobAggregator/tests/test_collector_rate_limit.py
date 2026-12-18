"""Tests de l'agrégation des messages 429 JobSpy (sans réseau)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import collector
import config
import linkedin_probe


class CollectorRateLimitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._probe = mock.patch.object(
            linkedin_probe,
            "PROBE_FILE",
            Path(self._tmp.name) / "linkedin_probe.jsonl",
        )
        self._probe.start()
        collector._reset_rate_limit_state()

    def tearDown(self) -> None:
        self._probe.stop()
        self._tmp.cleanup()
        collector._reset_rate_limit_state()

    def _rate_limited_jobs(self) -> pd.DataFrame:
        jobs = pd.DataFrame()
        jobs.attrs["errors"] = {
            "linkedin": "response status code 429 (blocked: use a proxy)"
        }
        return jobs

    def test_rate_limit_is_reported_once_but_queries_continue(self) -> None:
        jobs = self._rate_limited_jobs()
        with mock.patch.object(collector, "scrape_jobs", return_value=jobs):
            with self.assertLogs("collector", level="WARNING") as captured:
                collector.collect_for_query("linkedin", "3D Artist", 10)
                collector.collect_for_query("linkedin", "Artiste 3D", 10)

        self.assertEqual(len(captured.output), 1)
        self.assertIn("LinkedIn : requêtes limitées", captured.output[0])
        self.assertIn("La collecte passe aux autres sites", captured.output[0])
        self.assertEqual(collector._RATE_LIMIT_COUNTS["linkedin"], 2)

    def test_collect_all_continues_with_all_terms_after_rate_limit(self) -> None:
        calls: list[tuple[str, str]] = []

        def fake_collect_for_query(
            site: str, search_term: str, results_wanted: int
        ) -> pd.DataFrame:
            calls.append((site, search_term))
            if site == "linkedin" and search_term == "premier":
                collector._report_rate_limit("linkedin", "HTTP 429")
            return pd.DataFrame()

        with (
            mock.patch.object(
                collector, "collect_for_query", side_effect=fake_collect_for_query
            ),
            mock.patch.object(config, "SEARCH_DELAY_SECONDS", 0.0),
            self.assertLogs("collector", level="WARNING"),
        ):
            collector.collect_all(
                sites=["linkedin", "indeed"],
                terms=["premier", "second"],
                results_wanted=10,
            )

        self.assertIn(("linkedin", "premier"), calls)
        self.assertIn(("linkedin", "second"), calls)
        self.assertIn(("indeed", "premier"), calls)
        self.assertIn(("indeed", "second"), calls)
        self.assertEqual(collector._RATE_LIMIT_COUNTS["linkedin"], 1)

    def test_partial_jobs_are_kept_when_a_429_is_reported(self) -> None:
        jobs = pd.DataFrame(
            {"site": ["linkedin"], "job_url": ["https://example.test/1"]}
        )
        jobs.attrs["errors"] = {
            "linkedin": "response status code 429 (blocked: use a proxy)"
        }
        with mock.patch.object(collector, "scrape_jobs", return_value=jobs):
            with self.assertLogs("collector", level="WARNING"):
                result = collector.collect_for_query("linkedin", "Rendu 3D", 10)

        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]["job_url"], "https://example.test/1")

    def test_non_rate_limit_errors_keep_the_existing_detail(self) -> None:
        jobs = pd.DataFrame()
        jobs.attrs["errors"] = {"glassdoor": "unexpected page with no jobs"}
        with mock.patch.object(collector, "scrape_jobs", return_value=jobs):
            with self.assertLogs("collector", level="WARNING") as captured:
                collector.collect_for_query("glassdoor", "Archviz", 10)

        self.assertEqual(len(captured.output), 1)
        self.assertIn("Erreurs JobSpy", captured.output[0])

    def test_timeouts_are_reported_once_per_site(self) -> None:
        """Les délais dépassés d'un même site sont regroupés en un avertissement."""
        jobs = pd.DataFrame()
        jobs.attrs["warnings"] = {
            "hellowork": [
                "job 1: Failed to perform, curl: (28) Operation timed out "
                "after 15002 milliseconds with 0 bytes received.",
                "job 2: Failed to perform, curl: (28) Operation timed out "
                "after 15003 milliseconds with 0 bytes received.",
            ]
        }
        with mock.patch.object(collector, "scrape_jobs", return_value=jobs):
            with self.assertLogs("collector", level="WARNING") as captured:
                collector.collect_for_query("hellowork", "Archviz", 10)
                collector.collect_for_query("hellowork", "3D", 10)

        self.assertEqual(len(captured.output), 1)
        self.assertIn("HelloWork : fiches non téléchargées", captured.output[0])
        self.assertEqual(collector._TIMEOUT_COUNTS["hellowork"], 4)


if __name__ == "__main__":
    unittest.main()

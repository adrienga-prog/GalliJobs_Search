"""Tests de la cadence de collecte : ordre aléatoire, jitter, plafond LinkedIn."""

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


class CollectorCadenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._patches = [
            mock.patch.object(
                linkedin_probe,
                "PROBE_FILE",
                Path(self._tmp.name) / "linkedin_probe.jsonl",
            ),
            mock.patch.object(config, "LINKEDIN_RESULTS_WANTED", 10),
            mock.patch.object(config, "RANDOMIZE_QUERY_ORDER", True),
            mock.patch.object(config, "SEARCH_DELAY_SECONDS", 2.0),
            mock.patch.object(config, "SEARCH_DELAY_JITTER", 0.5),
            mock.patch.object(config, "LINKEDIN_EXTRA_DELAY_MIN", 4.0),
            mock.patch.object(config, "LINKEDIN_EXTRA_DELAY_MAX", 4.0),
        ]
        for patch in self._patches:
            patch.start()
        collector._reset_rate_limit_state()

    def tearDown(self) -> None:
        for patch in reversed(self._patches):
            patch.stop()
        self._tmp.cleanup()
        collector._reset_rate_limit_state()

    def test_linkedin_results_are_capped(self) -> None:
        captured: dict = {}

        def fake_scrape_jobs(**kwargs) -> pd.DataFrame:
            captured.update(kwargs)
            jobs = pd.DataFrame()
            jobs.attrs = {}
            return jobs

        with mock.patch.object(collector, "scrape_jobs", side_effect=fake_scrape_jobs):
            collector.collect_for_query("linkedin", "Archviz", 30)
            self.assertEqual(captured["results_wanted"], 10)
            collector.collect_for_query("indeed", "Archviz", 30)
            self.assertEqual(captured["results_wanted"], 30)

    def test_order_is_random_and_delays_are_jittered(self) -> None:
        calls: list[tuple[str, str]] = []
        pauses: list[float] = []

        def fake_collect(
            site: str, search_term: str, results_wanted: int
        ) -> pd.DataFrame:
            calls.append((site, search_term))
            return pd.DataFrame()

        with (
            mock.patch.object(collector, "collect_for_query", side_effect=fake_collect),
            mock.patch.object(
                collector.time, "sleep", side_effect=lambda value: pauses.append(value)
            ),
            mock.patch.object(
                collector.random, "shuffle", side_effect=lambda values: values.reverse()
            ),
        ):
            collector.collect_all(["linkedin", "indeed"], ["a", "b"], 10)

        # Ordre mélangé (inversé ici) : termes puis sites.
        self.assertEqual(
            calls,
            [
                ("indeed", "b"),
                ("linkedin", "b"),
                ("indeed", "a"),
                ("linkedin", "a"),
            ],
        )
        self.assertEqual(len(pauses), 3)
        # LinkedIn : 2 s (±50 %) + 4 s de pause supplémentaire -> 5 à 7 s.
        self.assertGreaterEqual(pauses[0], 5.0)
        self.assertLessEqual(pauses[0], 7.0)
        # Indeed : 2 s (±50 %) -> 1 à 3 s.
        self.assertGreaterEqual(pauses[1], 1.0)
        self.assertLessEqual(pauses[1], 3.0)
        self.assertGreaterEqual(pauses[2], 5.0)
        self.assertLessEqual(pauses[2], 7.0)

    def test_order_can_be_kept_fixed(self) -> None:
        calls: list[tuple[str, str]] = []

        def fake_collect(
            site: str, search_term: str, results_wanted: int
        ) -> pd.DataFrame:
            calls.append((site, search_term))
            return pd.DataFrame()

        with (
            mock.patch.object(config, "RANDOMIZE_QUERY_ORDER", False),
            mock.patch.object(collector, "collect_for_query", side_effect=fake_collect),
            mock.patch.object(collector.time, "sleep", return_value=None),
        ):
            collector.collect_all(["linkedin", "indeed"], ["a", "b"], 10)

        self.assertEqual(
            calls,
            [
                ("linkedin", "a"),
                ("indeed", "a"),
                ("linkedin", "b"),
                ("indeed", "b"),
            ],
        )


if __name__ == "__main__":
    unittest.main()

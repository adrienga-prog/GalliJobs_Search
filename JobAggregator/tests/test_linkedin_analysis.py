"""Tests de l'analyse des 429 LinkedIn (journaux synthétiques, sans réseau)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import analyze_linkedin_429 as analysis

LOG_TEXT = """\
2026-12-15 06:00:00 | INFO     | __main__ | === Début du profil archviz ===
2026-12-15 06:00:00 | INFO     | collector | Collecte | site=linkedin | recherche='Archviz' | demandées=30 | descriptions=non
2026-12-15 06:00:01 | DEBUG    | urllib3.connectionpool | https://www.linkedin.com:443 "GET /jobs-guest/jobs/api/seeMoreJobPostings/search?keywords=Archviz&start=0 HTTP/1.1" 200 3586
2026-12-15 06:00:07 | DEBUG    | urllib3.connectionpool | https://www.linkedin.com:443 "GET /jobs-guest/jobs/api/seeMoreJobPostings/search?keywords=Archviz&start=10 HTTP/1.1" 200 3586
2026-12-15 06:00:14 | DEBUG    | urllib3.connectionpool | https://www.linkedin.com:443 "GET /jobs-guest/jobs/api/seeMoreJobPostings/search?keywords=Archviz&start=20 HTTP/1.1" 429 24633
2026-12-15 06:00:14 | ERROR    | jobspy.linkedin | response status code 429 (blocked: use a proxy)
2026-12-15 06:00:14 | WARNING  | collector | Erreurs JobSpy | site=linkedin | {'linkedin': '429'}
2026-12-15 06:00:14 | INFO     | collector | Collecte terminée | site=linkedin | 'Archviz' | 20 offre(s) en 13.9 s
2026-12-15 06:00:20 | INFO     | collector | Collecte | site=linkedin | recherche='3ds Max' | demandées=30 | descriptions=non
2026-12-15 06:00:25 | INFO     | collector | Collecte terminée | site=linkedin | '3ds Max' | 0 offre(s) en 0.4 s
"""


def _write_log(directory: Path, name: str, text: str) -> Path:
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return path


class LinkedinLogParsingTests(unittest.TestCase):
    def test_parse_detects_queries_blockage_and_http_attempts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_log(Path(tmp), "aggregator.log", LOG_TEXT)
            records = analysis.parse_logs([path])

        self.assertEqual(len(records), 2)
        first, second = records
        self.assertEqual(first["profile"], "archviz")
        self.assertEqual(first["query_index"], 1)
        self.assertEqual(first["search_term"], "Archviz")
        self.assertTrue(first["blocked"])
        self.assertEqual(first["first_429_attempt"], 3)
        self.assertEqual(first["http_statuses"], [200, 200, 429])
        self.assertEqual(first["offers"], 20)
        self.assertEqual(first["duration_s"], 13.9)
        self.assertEqual(first["inter_http_s"], [6.0, 7.0])
        self.assertEqual(first["since_run_start_s"], 0.0)
        self.assertIsNone(first["since_previous_query_s"])

        self.assertEqual(second["query_index"], 2)
        self.assertFalse(second["blocked"])
        self.assertIsNone(second["first_429_attempt"])
        self.assertEqual(second["since_previous_query_s"], 6.0)

    def test_summarize_attempts_ranks_and_intervals(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_log(Path(tmp), "aggregator.log", LOG_TEXT)
            records = analysis.parse_logs([path])

        stats = analysis.summarize(records)

        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["blocked"], 1)
        self.assertEqual(stats["attempts"][3], 1)
        self.assertEqual(stats["first_query_rank"][1], 1)
        self.assertEqual(stats["successes_before"], [0])
        self.assertEqual(stats["http_gaps"], [6.0, 7.0])
        self.assertEqual(stats["hours"][6], 1)
        self.assertIn("Par jour", analysis.format_report(records, stats))

    def test_records_are_merged_without_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = _write_log(Path(tmp), "aggregator.log", LOG_TEXT)
            log_records = analysis.parse_logs([log_path])
            # Même recherche vue dans un second journal, sans détail HTTP.
            duplicated = dict(log_records[0])
            duplicated.update(
                source="log",
                file="collecte_archviz.log",
                http_statuses=[],
                first_429_attempt=None,
                inter_http_s=[],
                http_known=False,
            )
            merged = analysis.merge_records([[duplicated], log_records])

        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]["first_429_attempt"], 3)
        self.assertEqual(merged[0]["http_statuses"], [200, 200, 429])


class LinkedinProbeParsingTests(unittest.TestCase):
    def test_load_probe_and_filter_by_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "linkedin_probe.jsonl"
            line = {
                "timestamp": "2026-12-15T06:00:14+01:00",
                "run_id": "archviz-20261215-060000",
                "profile": "archviz",
                "query_index": 1,
                "search_term": "Archviz",
                "started_at": "2026-12-15T06:00:00+01:00",
                "ended_at": "2026-12-15T06:00:14+01:00",
                "duration_s": 13.9,
                "since_previous_query_s": None,
                "since_run_start_s": 0.0,
                "http_requests": 3,
                "http_ok": 2,
                "http_statuses": [200, 200, 429],
                "first_429_attempt": 3,
                "inter_http_s": [6.0, 7.0],
                "offers": 20,
                "blocked": True,
            }
            other = dict(
                line,
                profile="menage",
                search_term="Menage",
                run_id="menage-20261210-070000",
                started_at="2026-12-10T07:00:00+01:00",
            )
            path.write_text(
                json.dumps(line) + "\n" + json.dumps(other) + "\n",
                encoding="utf-8",
            )

            records = analysis.load_probe(path)

        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["first_429_attempt"], 3)
        self.assertTrue(records[0]["blocked"])
        self.assertEqual(records[0]["http_statuses"], [200, 200, 429])
        self.assertIsNone(records[0]["started_at"].tzinfo)
        self.assertEqual(len(analysis.filter_records(records, profile="archviz")), 1)
        self.assertEqual(len(analysis.filter_records(records, days=1)), 1)


if __name__ == "__main__":
    unittest.main()


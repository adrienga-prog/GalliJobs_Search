"""Tests du verrou de collecte (un seul passage à la fois)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_state


class CollectionLockTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "collecte.lock"
        self.patch = mock.patch.object(run_state, "LOCK_FILE", self.path)
        self.patch.start()

    def tearDown(self) -> None:
        self.patch.stop()
        self._tmp.cleanup()

    def _write(self, payload: dict) -> None:
        self.path.write_text(
            json.dumps(payload), encoding="utf-8"
        )

    def test_acquire_then_release(self) -> None:
        acquired, holder = run_state.acquire_lock("archviz")
        self.assertTrue(acquired)
        self.assertIsNone(holder)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["pid"], os.getpid())
        self.assertEqual(data["profile"], "archviz")

        self.assertTrue(run_state.release_lock())
        self.assertFalse(self.path.exists())
        self.assertIsNone(run_state.lock_holder())

    def test_running_collection_is_not_taken(self) -> None:
        self._write(
            {
                "profile": "jeu-video",
                "pid": os.getpid(),
                "started_at": time.time(),
                "started_display": "16/12/2026 15:00:00",
            }
        )

        acquired, holder = run_state.acquire_lock("archviz", wait_seconds=0)

        self.assertFalse(acquired)
        assert holder is not None
        self.assertEqual(holder["profile"], "jeu-video")

    def test_stale_lock_is_replaced(self) -> None:
        self._write(
            {
                "profile": "jeu-video",
                "pid": 999_999,
                "started_at": time.time() - 120,
                "started_display": "16/12/2026 13:00:00",
            }
        )

        acquired, holder = run_state.acquire_lock("archviz")

        self.assertTrue(acquired)
        self.assertIsNone(holder)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["profile"], "archviz")

    def test_release_does_not_remove_a_foreign_lock(self) -> None:
        self._write(
            {
                "profile": "jeu-video",
                "pid": 999_999,
                "started_at": time.time(),
                "started_display": "16/12/2026 15:00:00",
            }
        )

        self.assertFalse(run_state.release_lock())
        self.assertTrue(self.path.exists())


if __name__ == "__main__":
    unittest.main()

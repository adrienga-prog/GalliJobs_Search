"""Tests du fichier d'état de collecte (interface + tâches planifiées)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_state


class RunStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "run_state.json"
        self.patches = [
            mock.patch.object(run_state, "STATE_FILE", self.path),
            mock.patch.object(run_state, "pid_alive", return_value=True),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self._tmp.cleanup()

    def test_begin_finish_and_clear(self) -> None:
        run_state.begin("menage")
        snapshot = run_state.snapshot()
        self.assertIsNotNone(snapshot)
        assert snapshot is not None
        self.assertTrue(snapshot["running"])
        self.assertEqual(snapshot["profile"], "menage")

        run_state.finish_current(returncode=0)
        snapshot = run_state.snapshot()
        assert snapshot is not None
        self.assertFalse(snapshot["running"])
        self.assertEqual(snapshot["returncode"], 0)

        self.assertTrue(run_state.clear())
        self.assertIsNone(run_state.snapshot())

    def test_running_state_is_not_cleared(self) -> None:
        run_state.begin("menage")
        self.assertFalse(run_state.clear())
        self.assertIsNotNone(run_state.snapshot())

    def test_stale_process_is_reported_finished(self) -> None:
        run_state.begin("menage")
        with mock.patch.object(run_state, "pid_alive", return_value=False):
            snapshot = run_state.snapshot()

        self.assertIsNotNone(snapshot)
        assert snapshot is not None
        self.assertFalse(snapshot["running"])
        self.assertEqual(snapshot["returncode"], -1)

    def test_finish_external_pid(self) -> None:
        run_state.begin("menage")
        snapshot = run_state.snapshot()
        assert snapshot is not None
        pid = snapshot["pid"]

        run_state.finish_pid(pid, returncode=-1, error="arrêt demandé")
        snapshot = run_state.snapshot()

        assert snapshot is not None
        self.assertFalse(snapshot["running"])
        self.assertEqual(snapshot["returncode"], -1)
        self.assertEqual(snapshot["error"], "arrêt demandé")

    def test_dismiss_and_show_finished_run(self) -> None:
        run_state.begin("menage")
        run_state.finish_current(returncode=0)

        self.assertTrue(run_state.set_dismissed(True))
        snapshot = run_state.snapshot()
        assert snapshot is not None
        self.assertTrue(snapshot["dismissed"])

        self.assertTrue(run_state.set_dismissed(False))
        snapshot = run_state.snapshot()
        assert snapshot is not None
        self.assertFalse(snapshot["dismissed"])


if __name__ == "__main__":
    unittest.main()

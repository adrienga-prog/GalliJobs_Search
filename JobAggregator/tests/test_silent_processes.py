"""Tests : aucun processus console ne doit ouvrir de fenêtre.

L'interface tourne souvent sans console (pythonw, icône de la zone de
notification). Sous Windows, chaque ``powershell.exe`` ou ``taskkill`` lancé
sans le drapeau ``CREATE_NO_WINDOW`` ouvre une fenêtre visible : ces tests
verrouillent le drapeau sur tous les lancements (statut des tâches, pause,
application d'une fréquence, recalage, renommage, arrêt, collecte).
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_state
import scheduling
import webapp

_WINDOWS_FLAG = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_TASK = {"name": "GalliJobs Search - exemple", "state": "Ready"}


class SchedulingHiddenTests(unittest.TestCase):
    """Les requêtes PowerShell de scheduling.py restent invisibles."""

    def setUp(self) -> None:
        scheduling._tasks_cache = None
        scheduling._tasks_cache_at = 0.0
        self.addCleanup(setattr, scheduling, "_tasks_cache", None)

    def _completed(
        self, tasks: list[dict] | None = None
    ) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(
            args=["powershell"],
            returncode=0,
            stdout=json.dumps(tasks or []),
            stderr="",
        )

    def _assert_hidden(self, func, tasks: list[dict] | None = None) -> None:
        with mock.patch.object(scheduling, "IS_WINDOWS", True), mock.patch(
            "scheduling.subprocess.run", return_value=self._completed(tasks)
        ) as run:
            func()
        self.assertTrue(run.called, "aucun processus lancé")
        for call in run.call_args_list:
            self.assertEqual(
                call.kwargs.get("creationflags"),
                _WINDOWS_FLAG,
                f"fenêtre console possible : {call}",
            )

    def test_flag_is_the_windows_constant(self) -> None:
        self.assertEqual(scheduling.CREATE_NO_WINDOW, _WINDOWS_FLAG)
        if sys.platform.startswith("win"):
            # 0 signifierait « console normale » : la fenêtre reviendrait.
            self.assertNotEqual(scheduling.CREATE_NO_WINDOW, 0)

    def test_status_query_is_hidden(self) -> None:
        self._assert_hidden(lambda: scheduling.tasks_status(force=True))

    def test_pause_is_hidden(self) -> None:
        self._assert_hidden(lambda: scheduling.set_paused(True))

    def test_remove_is_hidden(self) -> None:
        self._assert_hidden(
            lambda: scheduling.remove_profile_task("exemple"), [_TASK]
        )

    def test_apply_is_hidden(self) -> None:
        with mock.patch("profiles.is_profile_enabled", return_value=True):
            self._assert_hidden(lambda: scheduling.apply(None))

    def test_reset_after_manual_is_hidden(self) -> None:
        self._assert_hidden(
            lambda: scheduling.reset_after_manual(["exemple"]), [_TASK]
        )

    def test_rename_is_hidden(self) -> None:
        self._assert_hidden(
            lambda: scheduling.rename_task(
                "exemple", "exemple2", "Collecte_exemple2.bat"
            )
        )

    def test_rename_keeps_the_hidden_launcher(self) -> None:
        """Une tâche renommée reprend le lanceur masqué, pas le .bat direct."""
        completed = self._completed()
        with mock.patch(
            "scheduling.subprocess.run", return_value=completed
        ) as run:
            scheduling.rename_task(
                "exemple", "exemple2", "Collecte_exemple2.bat"
            )
        command = run.call_args.args[0]
        script = command[-1]
        self.assertIn("wscript.exe", script)
        self.assertIn("Lancer_collecte_cachee.vbs", script)


class RunStateHiddenTests(unittest.TestCase):
    """L'arrêt d'une collecte externe ne montre pas de fenêtre taskkill."""

    def test_terminate_hides_taskkill_window(self) -> None:
        with mock.patch("os.name", "nt"), mock.patch.object(
            run_state, "pid_alive", return_value=True
        ), mock.patch("run_state.subprocess.run", return_value=mock.Mock()) as run:
            self.assertTrue(run_state.terminate(4242))
        self.assertEqual(run.call_args.kwargs.get("creationflags"), _WINDOWS_FLAG)
        self.assertEqual(run_state.CREATE_NO_WINDOW, _WINDOWS_FLAG)


class WebappHiddenTests(unittest.TestCase):
    """La collecte lancée depuis l'interface n'ouvre pas de console."""

    @staticmethod
    def _restore_run(saved: dict) -> None:
        handle = webapp.RUN.get("handle")
        if handle is not None:
            try:
                handle.close()
            except OSError:
                pass
        webapp.RUN.clear()
        webapp.RUN.update(saved)

    def test_collection_process_stays_hidden(self) -> None:
        saved = dict(webapp.RUN)
        self.addCleanup(self._restore_run, saved)
        process = mock.Mock()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.object(
                webapp, "RUN_LOG", base / "webapp_run.log"
            ), mock.patch.object(
                webapp, "RUN_PROGRESS", base / "webapp_progress.json"
            ), mock.patch.object(
                webapp.run_summary, "clear"
            ), mock.patch.object(
                webapp.debug_log, "enabled", return_value=False
            ), mock.patch(
                "webapp.subprocess.Popen", return_value=process
            ) as popen:
                webapp._spawn_run_locked("exemple")
                handle = webapp.RUN.get("handle")
                if handle is not None:
                    handle.close()
                    webapp.RUN["handle"] = None

        self.assertEqual(
            popen.call_args.kwargs.get("creationflags"), _WINDOWS_FLAG
        )
        self.assertEqual(webapp.CREATE_NO_WINDOW, _WINDOWS_FLAG)


if __name__ == "__main__":
    unittest.main()

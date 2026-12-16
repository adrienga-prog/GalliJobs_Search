"""Tests de validation des réglages de planification (une fréquence par profil)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import scheduling
from scheduling import normalize_interval


class SchedulingTests(unittest.TestCase):
    def test_normalize_interval(self) -> None:
        self.assertEqual(normalize_interval(2), 2)
        self.assertEqual(normalize_interval("3"), 3)
        self.assertEqual(normalize_interval(1), 1)
        self.assertEqual(normalize_interval(24), 24)

    def test_invalid_interval(self) -> None:
        for value in (0, 25, "abc", None, ""):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    normalize_interval(value)


class ProfileIntervalTests(unittest.TestCase):
    """La fréquence est enregistrée dans le settings.json du profil."""

    def setUp(self) -> None:
        self._settings_file = config.SETTINGS_FILE
        self._schedule_file = scheduling.SCHEDULE_FILE

    def tearDown(self) -> None:
        config.SETTINGS_FILE = self._settings_file
        scheduling.SCHEDULE_FILE = self._schedule_file

    def _use_temp_profile(self, settings: dict | None = None) -> Path:
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory, True)
        config.SETTINGS_FILE = directory / "settings.json"
        scheduling.SCHEDULE_FILE = directory / "legacy_schedule.json"
        if settings is not None:
            config.SETTINGS_FILE.write_text(
                json.dumps(settings), encoding="utf-8"
            )
        return directory

    def test_save_interval_writes_profile_settings(self) -> None:
        self._use_temp_profile({"search": {"location": "France"}})
        saved = scheduling.save_interval(3)
        self.assertEqual(saved["interval_hours"], 3)
        data = json.loads(config.SETTINGS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(data["schedule"], {"interval_hours": 3})
        # Les autres sections du profil sont préservées.
        self.assertEqual(data["search"], {"location": "France"})
        self.assertEqual(scheduling.load()["interval_hours"], 3)

    def test_invalid_interval_is_rejected(self) -> None:
        self._use_temp_profile(None)
        with self.assertRaises(ValueError):
            scheduling.save_interval(0)
        self.assertFalse(config.SETTINGS_FILE.exists())

    def test_legacy_global_frequency_is_used_as_fallback(self) -> None:
        self._use_temp_profile({"search": {}})
        scheduling.SCHEDULE_FILE.write_text(
            json.dumps({"interval_hours": 5, "start_time": "08:00"}),
            encoding="utf-8",
        )
        self.assertEqual(scheduling.load()["interval_hours"], 5)

    def test_saved_frequency_wins_over_legacy(self) -> None:
        self._use_temp_profile({"schedule": {"interval_hours": 4}})
        scheduling.SCHEDULE_FILE.write_text(
            json.dumps({"interval_hours": 5}), encoding="utf-8"
        )
        self.assertEqual(scheduling.load()["interval_hours"], 4)

    def test_default_frequency_without_any_setting(self) -> None:
        self._use_temp_profile({"search": {}})
        self.assertEqual(
            scheduling.load()["interval_hours"], scheduling.DEFAULT_INTERVAL_HOURS
        )


class ApplyTests(unittest.TestCase):
    """« Appliquer la fréquence » ne cible que le profil affiché."""

    def test_apply_targets_only_current_profile(self) -> None:
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="", stderr=""
        )
        with mock.patch.object(scheduling, "IS_WINDOWS", True), mock.patch(
            "scheduling.subprocess.run", return_value=completed
        ) as run:
            ok, message, schedule = scheduling.apply(None)

        self.assertTrue(ok)
        command = run.call_args.args[0]
        self.assertIn("-File", command)
        self.assertIn(str(scheduling.BASE_DIR / "Planifier_collecte.ps1"), command)
        # Uniquement le profil actif : ni heure de départ, ni fréquence imposée
        # à tous les profils, ni suppression des autres tâches.
        self.assertIn("-Profils", command)
        self.assertEqual(
            command[command.index("-Profils") + 1], config.PROFILE_NAME
        )
        self.assertNotIn("-Heures", command)
        self.assertNotIn("-Debut", command)
        self.assertNotIn("-Exclusif", command)
        self.assertIn("interval_hours", schedule)
        self.assertIn(config.PROFILE_NAME, message)

    def test_profile_task_finds_the_task_of_the_current_profile(self) -> None:
        name = "GalliJobs Search - " + config.PROFILE_NAME
        status = {"tasks": [{"name": "GalliJobs Search - autre"}, {"name": name}]}
        task = scheduling.profile_task(status)
        self.assertIsNotNone(task)
        if task is None:  # pour les vérificateurs de type
            return
        self.assertEqual(task["name"], name)
        self.assertIsNone(scheduling.profile_task({"tasks": []}))
        self.assertIsNone(scheduling.profile_task({}))


class ResetChronoAfterManualTests(unittest.TestCase):
    """Une collecte manuelle recale les tâches existantes de N heures."""

    def test_reset_builds_command_for_existing_tasks(self) -> None:
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="", stderr=""
        )
        with mock.patch.object(scheduling, "IS_WINDOWS", True), mock.patch.object(
            scheduling,
            "tasks_status",
            return_value={
                "tasks": [
                    {"name": "GalliJobs Search - archviz"},
                    {"name": "GalliJobs Search - drone"},
                ]
            },
        ) as status, mock.patch(
            "scheduling.subprocess.run", return_value=completed
        ) as run:
            ok, message = scheduling.reset_after_manual(
                ["archviz", "jeu-video", "drone"]
            )

        self.assertTrue(ok)
        command = run.call_args.args[0]
        self.assertIn("-ResetChrono", command)
        self.assertEqual(
            command[command.index("-Profils") + 1], "archviz,drone"
        )
        self.assertIn("archviz", message)
        self.assertIn("drone", message)
        status.assert_called_with(force=True)

    def test_reset_ignores_profiles_without_task(self) -> None:
        with mock.patch.object(scheduling, "IS_WINDOWS", True), mock.patch.object(
            scheduling, "tasks_status", return_value={"tasks": []}
        ), mock.patch("scheduling.subprocess.run") as run:
            ok, message = scheduling.reset_after_manual(["archviz"])

        self.assertTrue(ok)
        self.assertIn("Aucune tâche", message)
        run.assert_not_called()

    def test_reset_failure_is_reported(self) -> None:
        completed = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr="boom"
        )
        with mock.patch.object(scheduling, "IS_WINDOWS", True), mock.patch.object(
            scheduling,
            "tasks_status",
            return_value={"tasks": [{"name": "GalliJobs Search - archviz"}]},
        ), mock.patch("scheduling.subprocess.run", return_value=completed):
            ok, message = scheduling.reset_after_manual(["archviz"])

        self.assertFalse(ok)
        self.assertIn("échoué", message)


class PauseTests(unittest.TestCase):
    """Mise en pause : désactivation / réactivation des tâches Windows."""

    def setUp(self) -> None:
        scheduling._tasks_cache = None
        scheduling._tasks_cache_at = 0.0

    def tearDown(self) -> None:
        scheduling._tasks_cache = None
        scheduling._tasks_cache_at = 0.0

    def test_paused_detects_disabled_tasks(self) -> None:
        with mock.patch.object(
            scheduling,
            "tasks_status",
            return_value={"tasks": [{"state": "Disabled"}, {"state": "disabled"}]},
        ):
            self.assertTrue(scheduling.paused())

    def test_paused_ignores_ready_or_missing_tasks(self) -> None:
        for status in (
            {"tasks": [{"state": "Ready"}]},
            {"tasks": [{"state": "Disabled"}, {"state": "Ready"}]},
            {"tasks": []},
            {},
        ):
            with self.subTest(status=status):
                with mock.patch.object(
                    scheduling, "tasks_status", return_value=status
                ):
                    self.assertFalse(scheduling.paused())

    def test_set_paused_disables_tasks(self) -> None:
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="OK", stderr=""
        )
        with mock.patch.object(scheduling, "IS_WINDOWS", True), mock.patch(
            "scheduling.subprocess.run", return_value=completed
        ) as run, mock.patch.object(scheduling, "tasks_status") as status:
            ok, message = scheduling.set_paused(True)

        self.assertTrue(ok)
        self.assertIn("pause", message)
        script = run.call_args.args[0][-1]
        self.assertIn("Disable-ScheduledTask", script)
        self.assertIn("GalliJobs Search - *", script)
        status.assert_called_with(force=True)

    def test_set_paused_resumes_tasks(self) -> None:
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="OK", stderr=""
        )
        with mock.patch.object(scheduling, "IS_WINDOWS", True), mock.patch(
            "scheduling.subprocess.run", return_value=completed
        ) as run, mock.patch.object(scheduling, "tasks_status"):
            ok, message = scheduling.set_paused(False)

        self.assertTrue(ok)
        self.assertIn("réactivées", message)
        self.assertIn("Enable-ScheduledTask", run.call_args.args[0][-1])

    def test_set_paused_without_tasks(self) -> None:
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="NO_TASK", stderr=""
        )
        with mock.patch.object(scheduling, "IS_WINDOWS", True), mock.patch(
            "scheduling.subprocess.run", return_value=completed
        ):
            ok, message = scheduling.set_paused(True)

        self.assertFalse(ok)
        self.assertIn("Aucune tâche", message)

    def test_set_paused_requires_windows(self) -> None:
        with mock.patch.object(scheduling, "IS_WINDOWS", False):
            ok, message = scheduling.set_paused(True)

        self.assertFalse(ok)
        self.assertIn("Windows", message)


class TasksStatusTests(unittest.TestCase):
    """Lecture de l'état réel des tâches planifiées Windows."""

    def setUp(self) -> None:
        scheduling._tasks_cache = None
        scheduling._tasks_cache_at = 0.0

    def tearDown(self) -> None:
        scheduling._tasks_cache = None
        scheduling._tasks_cache_at = 0.0

    @staticmethod
    def _completed(stdout: str, returncode: int = 0) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(
            args=["powershell"], returncode=returncode, stdout=stdout, stderr=""
        )

    def _status(self, stdout: str, returncode: int = 0) -> tuple[dict, mock.Mock]:
        with mock.patch.object(scheduling, "IS_WINDOWS", True), mock.patch(
            "scheduling.subprocess.run",
            return_value=self._completed(stdout, returncode),
        ) as run:
            return scheduling.tasks_status(force=True), run

    def test_two_tasks_are_read(self) -> None:
        output = json.dumps(
            [
                {
                    "name": "GalliJobs Search - archviz",
                    "state": "Ready",
                    "next_run": "2026-12-15T02:00:00",
                    "interval": "PT2H",
                    "start": "08:00",
                },
                {
                    "name": "GalliJobs Search - drone",
                    "state": "Ready",
                    "next_run": "2026-12-15T02:20:00",
                    "interval": "PT2H",
                    "start": "08:20",
                },
            ]
        )
        status, run = self._status(output)
        self.assertTrue(status["checked"])
        self.assertTrue(status["applied"])
        self.assertEqual(len(status["tasks"]), 2)
        # Prochaine exécution = la plus proche, au format ISO local.
        self.assertEqual(status["next_run"], "2026-12-15T02:00:00")
        # Fréquence réellement programmée (celle des déclencheurs Windows).
        self.assertEqual(status["interval_hours"], 2)
        self.assertEqual(status["start_time"], "08:00")
        self.assertIn("GalliJobs Search - ", run.call_args.args[0][-1])

    def test_saved_and_planned_intervals_are_exposed(self) -> None:
        """Le bandeau compare la fréquence enregistrée et celle des tâches."""
        output = json.dumps(
            [
                {
                    "name": "A",
                    "state": "Ready",
                    "next_run": None,
                    "interval": "PT2H",
                    "start": "08:00",
                },
                {
                    "name": "B",
                    "state": "Ready",
                    "next_run": None,
                    "interval": "PT1H",
                    "start": "08:10",
                },
                {
                    "name": "C",
                    "state": "Ready",
                    "next_run": None,
                    "interval": "PT2H",
                    "start": "08:20",
                },
            ]
        )
        status, _ = self._status(output)
        # Fréquence majoritaire parmi les tâches : 2 h.
        self.assertEqual(status["interval_hours"], 2)
        self.assertEqual(status["start_time"], "08:00")

    def test_task_settings_and_missed_runs_are_exposed(self) -> None:
        output = json.dumps(
            [
                {
                    "name": "GalliJobs Search - archviz",
                    "state": "Ready",
                    "next_run": "2026-12-16T20:17:00",
                    "last_run": "2026-12-16T14:17:00",
                    "missed": 2,
                    "policy": "IgnoreNew",
                    "start_when_available": False,
                    "disallow_on_battery": True,
                    "interval": "PT6H",
                    "start": "14:17",
                }
            ]
        )
        status, _ = self._status(output)
        task = status["tasks"][0]

        self.assertEqual(task["last_run"], "2026-12-16T14:17:00")
        self.assertEqual(task["missed_runs"], 2)
        self.assertEqual(task["multiple_instances"], "IgnoreNew")
        self.assertFalse(task["start_when_available"])
        self.assertTrue(task["disallow_on_battery"])
        self.assertEqual(status["missed_runs"], 2)

    def test_duration_parsing(self) -> None:
        self.assertEqual(scheduling._parse_duration_hours("PT2H"), 2)
        self.assertEqual(scheduling._parse_duration_hours("PT90M"), 1.5)
        self.assertEqual(scheduling._parse_duration_hours("PT1H30M"), 1.5)
        self.assertEqual(scheduling._parse_duration_hours("P1D"), 24)
        self.assertIsNone(scheduling._parse_duration_hours(""))
        self.assertIsNone(scheduling._parse_duration_hours(None))
        self.assertIsNone(scheduling._parse_duration_hours("2 heures"))

    def test_single_task_object(self) -> None:
        output = json.dumps(
            {
                "name": "GalliJobs Search - archviz",
                "state": "Disabled",
                "next_run": None,
                "interval": "PT1H",
                "start": "08:00",
            }
        )
        status, _ = self._status(output)
        self.assertTrue(status["checked"])
        self.assertTrue(status["applied"])
        self.assertIsNone(status["next_run"])
        self.assertEqual(status["interval_hours"], 1)

    def test_no_task_means_pending(self) -> None:
        status, _ = self._status("[]")
        self.assertTrue(status["checked"])
        self.assertFalse(status["applied"])
        self.assertEqual(status["tasks"], [])
        self.assertIsNone(status["next_run"])
        self.assertIsNone(status["interval_hours"])
        self.assertIsNone(status["start_time"])

    def test_windows_unavailable_or_errors(self) -> None:
        self.assertFalse(self._status("[]", returncode=1)[0]["checked"])
        self.assertFalse(self._status("pas du json")[0]["checked"])

        with mock.patch.object(scheduling, "IS_WINDOWS", False), mock.patch(
            "scheduling.subprocess.run"
        ) as run:
            status = scheduling.tasks_status(force=True)
        self.assertFalse(status["checked"])
        run.assert_not_called()

    def test_result_is_cached(self) -> None:
        with mock.patch.object(scheduling, "IS_WINDOWS", True), mock.patch(
            "scheduling.subprocess.run",
            return_value=self._completed("[]"),
        ) as run:
            scheduling.tasks_status()
            scheduling.tasks_status()
            scheduling.tasks_status(force=True)
        self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()

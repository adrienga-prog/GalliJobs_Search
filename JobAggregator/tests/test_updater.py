"""Tests du service de mise à jour (sans réseau, sans processus lancé).

Lancer : python tests/test_updater.py
"""

from __future__ import annotations

import base64
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import updater

REPO_ROOT = Path(__file__).resolve().parents[2]
WEB_DIR = Path(__file__).resolve().parents[1] / "web"


class VersionTests(unittest.TestCase):
    def test_parse_version(self) -> None:
        self.assertEqual(updater.parse_version("1.3.0"), (1, 3, 0))
        self.assertEqual(updater.parse_version(" v1.2.2\n"), (1, 2, 2))
        self.assertEqual(updater.parse_version("1.3.0-beta"), (1, 3, 0))
        self.assertEqual(updater.parse_version(""), ())
        self.assertEqual(updater.parse_version(None), ())

    def test_is_newer(self) -> None:
        self.assertTrue(updater.is_newer("1.3.0", "1.2.2"))
        self.assertTrue(updater.is_newer("2.0", "1.9.9"))
        self.assertFalse(updater.is_newer("1.2.2", "1.2.2"))
        self.assertFalse(updater.is_newer("1.2.1", "1.2.2"))
        self.assertFalse(updater.is_newer("", "1.2.2"))


class FetchTests(unittest.TestCase):
    """La version publiée est lue via l'API GitHub, avec repli sur le fichier brut."""

    @staticmethod
    def _api_response(version: str) -> mock.Mock:
        response = mock.Mock()
        response.json.return_value = {
            "encoding": "base64",
            "content": base64.b64encode(
                (version + "\n").encode("utf-8")
            ).decode("ascii"),
        }
        return response

    def test_reads_the_version_from_the_contents_api(self) -> None:
        with mock.patch.object(
            updater.requests, "get", return_value=self._api_response("1.3.5")
        ) as get:
            self.assertEqual(updater.fetch_remote_version(), "1.3.5")
        self.assertEqual(get.call_args.args[0], updater.CONTENTS_URL)

    def test_falls_back_to_the_raw_file(self) -> None:
        raw = mock.Mock()
        raw.text = "1.3.5\n"
        error = updater.requests.RequestException("quota")
        with mock.patch.object(
            updater.requests, "get", side_effect=[error, raw]
        ) as get:
            self.assertEqual(updater.fetch_remote_version(), "1.3.5")
        self.assertIn("?v=", get.call_args_list[1].args[0])

    def test_invalid_payload_is_ignored(self) -> None:
        self.assertEqual(updater._decode_contents(None), "")
        self.assertEqual(
            updater._decode_contents({"encoding": "utf-8", "content": "1.3.5"}),
            "",
        )

    def test_network_error_is_reported(self) -> None:
        with mock.patch.object(
            updater.requests,
            "get",
            side_effect=updater.requests.RequestException("boom"),
        ):
            with self.assertRaises(updater.UpdaterError):
                updater.fetch_remote_version()


class UpdaterStateTests(unittest.TestCase):
    """Étatpersisté, vérification et garde-fous, dans un dossier temporaire."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.install = base / "install"
        app = self.install / "JobAggregator"
        app.mkdir(parents=True)
        (app / "main.py").write_text("", encoding="utf-8")
        (self.install / "GalliJobs_Search_INSTALL.ps1").write_text(
            "", encoding="utf-8"
        )
        (self.install / "VERSION").write_text("1.2.2\n", encoding="utf-8")
        state_dir = base / "state"
        for name, value in (
            ("INSTALL_DIR", self.install),
            ("LOCAL_VERSION_FILE", self.install / "VERSION"),
            ("STATE_DIR", state_dir),
            ("STATE_FILE", state_dir / "update_state.json"),
            ("APPLY_FILE", state_dir / "update_apply.json"),
            ("LAUNCHER_FILE", state_dir / "GalliJobsUpdate.ps1"),
            ("LOG_FILE", state_dir / "update.log"),
        ):
            patcher = mock.patch.object(updater, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        updater._LOCAL_CHANGES_CACHE.update(at=0.0, value=False)
        self.addCleanup(updater._LOCAL_CHANGES_CACHE.update, at=0.0, value=False)
        for target, value in (
            ("_local_changes", False),
            ("_windows", True),
        ):
            patcher = mock.patch.object(updater, target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(updater.run_state, "lock_holder", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _check(self, remote: str = "1.3.0") -> dict:
        with mock.patch.object(
            updater, "fetch_remote_version", return_value=remote
        ):
            return updater.check(force=True)

    def test_current_version_reads_the_version_file(self) -> None:
        self.assertEqual(updater.current_version(), "1.2.2")

    def test_status_without_check_is_not_available(self) -> None:
        state = updater.status()
        self.assertFalse(state["available"])
        self.assertEqual(state["current"], "1.2.2")
        # Une nouvelle version est proposée, elle ne s'installe pas seule.
        self.assertEqual(state["mode"], "ask")
        self.assertFalse(state["applying"])

    def test_legacy_auto_mode_becomes_ask(self) -> None:
        updater.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        updater.STATE_FILE.write_text(
            json.dumps({"mode": "auto"}), encoding="utf-8"
        )
        self.assertEqual(updater.mode(), "ask")
        saved = json.loads(updater.STATE_FILE.read_text(encoding="utf-8"))
        self.assertTrue(saved["mode_migrated"])

    def test_legacy_off_mode_is_kept(self) -> None:
        updater.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        updater.STATE_FILE.write_text(json.dumps({"mode": "off"}), encoding="utf-8")
        self.assertEqual(updater.mode(), "off")

    def test_check_reports_a_newer_version(self) -> None:
        state = self._check()
        self.assertTrue(state["available"])
        self.assertEqual(state["remote"], "1.3.0")
        self.assertIsNone(state["last_error"])
        self.assertTrue(state["checked_at"])
        saved = json.loads(updater.STATE_FILE.read_text(encoding="utf-8"))
        self.assertEqual(saved["remote_version"], "1.3.0")

    def test_check_keeps_a_network_error(self) -> None:
        with mock.patch.object(
            updater,
            "fetch_remote_version",
            side_effect=updater.UpdaterError("Dépôt injoignable"),
        ):
            state = updater.check(force=True)
        self.assertFalse(state["available"])
        self.assertEqual(state["last_error"], "Dépôt injoignable")

    def test_mode_validation_and_persistence(self) -> None:
        with self.assertRaises(ValueError):
            updater.set_mode("parfois")
        state = updater.set_mode("ask")
        self.assertEqual(state["mode"], "ask")
        self.assertEqual(updater.mode(), "ask")
        state = updater.set_mode("auto")
        self.assertEqual(state["mode"], "auto")

    def test_snooze_hides_the_update_then_auto_restores_it(self) -> None:
        self._check()
        self.assertTrue(updater.status()["available"])
        self.assertTrue(updater.snooze()["snoozed"])
        self.assertIsNone(updater.should_auto_apply(idle=1000))
        updater.set_mode("auto")
        self.assertFalse(updater.status()["snoozed"])

    def test_blocked_reason_reports_a_running_collection(self) -> None:
        with mock.patch.object(
            updater.run_state,
            "lock_holder",
            return_value={"profile": "exemple", "pid": 4321},
        ):
            reason = updater.blocked_reason()
        self.assertIn("collecte", reason)
        self.assertIn("exemple", reason)


class LauncherTests(unittest.TestCase):
    """Le script d'installation est autonome et lisible par PowerShell 5.1."""

    def test_script_is_ascii_crlf_and_complete(self) -> None:
        script = updater.build_launcher_script(
            Path(r"C:\Program Files\GalliJobs Search"), version="1.3.0"
        )
        script.encode("ascii")
        self.assertIn("-Action Update", script)
        self.assertIn("collecte.lock", script)
        self.assertIn("Arreter_serveur.ps1", script)
        self.assertIn("tray_app.py", script)
        self.assertIn("Demarrer_interface.bat", script)
        self.assertIn("update.log", script)
        self.assertIn(updater.ARCHIVE_URL, script)
        self.assertIn(updater.INSTALLER_URL, script)
        self.assertIn('"1.3.0"', script)
        self.assertNotIn("@@", script)
        self.assertNotIn("\n", script.replace("\r\n", ""))

    def test_script_runs_the_installer_silently(self) -> None:
        script = updater.build_launcher_script(Path(r"C:\GalliJobs_Search"))
        self.assertIn("-Silent", script)
        self.assertIn("-NoPause", script)
        # L'interface est relancée par le script, pas par l'installateur.
        self.assertIn("-NoLaunch", script)

    def test_script_logs_next_to_the_program_logs(self) -> None:
        script = updater.build_launcher_script(Path(r"C:\GalliJobs_Search"))
        # Le journal est transmis par updater.apply() (-LogPath) et chaque
        # étape y laisse une ligne.
        self.assertIn("[string]$LogPath", script)
        self.assertIn("Port 8000 libre", script)
        self.assertIn("Installateur telecharge", script)
        self.assertIn("Interface a l'ecoute", script)


class TempInstallMixin:
    """Dossier d'installation et état temporaires, sans réseau ni processus."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.install = base / "install"
        app = self.install / "JobAggregator"
        app.mkdir(parents=True)
        (app / "main.py").write_text("", encoding="utf-8")
        (self.install / "GalliJobs_Search_INSTALL.ps1").write_text(
            "", encoding="utf-8"
        )
        (self.install / "VERSION").write_text("1.2.2\n", encoding="utf-8")
        state_dir = base / "state"
        for name, value in (
            ("INSTALL_DIR", self.install),
            ("LOCAL_VERSION_FILE", self.install / "VERSION"),
            ("STATE_DIR", state_dir),
            ("STATE_FILE", state_dir / "update_state.json"),
            ("APPLY_FILE", state_dir / "update_apply.json"),
            ("LAUNCHER_FILE", state_dir / "GalliJobsUpdate.ps1"),
            ("LOG_FILE", state_dir / "update.log"),
        ):
            patcher = mock.patch.object(updater, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for target, value in (
            ("_local_changes", False),
            ("_windows", True),
        ):
            patcher = mock.patch.object(updater, target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(updater.run_state, "pid_alive", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(
            updater.run_state, "lock_holder", return_value=None
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        with mock.patch.object(
            updater, "fetch_remote_version", return_value="1.3.0"
        ):
            updater.check(force=True)


class ApplyTests(TempInstallMixin, unittest.TestCase):
    """Lancement de la mise à jour (aucun processus créé)."""

    def test_apply_spawns_the_updater_and_marks_the_attempt(self) -> None:
        process = SimpleNamespace(pid=4242)
        with mock.patch.object(
            updater.subprocess, "Popen", return_value=process
        ) as popen:
            result = updater.apply()
        command = popen.call_args.args[0]
        self.assertIn("powershell.exe", command)
        self.assertIn("-InstallDir", command)
        self.assertIn(str(self.install), command)
        self.assertIn("-LogPath", command)
        self.assertTrue(result["started"])
        launcher = updater.LAUNCHER_FILE.read_text(encoding="utf-8")
        self.assertIn("-Action Update", launcher)
        marker = json.loads(updater.APPLY_FILE.read_text(encoding="utf-8"))
        self.assertEqual(marker["pid"], 4242)
        self.assertEqual(marker["version"], "1.3.0")
        state = json.loads(updater.STATE_FILE.read_text(encoding="utf-8"))
        self.assertEqual(state["last_attempt_version"], "1.3.0")
        self.assertTrue(updater.apply_in_progress())

    def test_apply_refuses_while_a_collection_runs(self) -> None:
        with mock.patch.object(
            updater.run_state,
            "lock_holder",
            return_value={"profile": "exemple", "pid": 99},
        ):
            with self.assertRaises(updater.UpdaterError):
                updater.apply()
        self.assertFalse(updater.LAUNCHER_FILE.exists())

    def test_apply_needs_the_installer(self) -> None:
        (self.install / "GalliJobs_Search_INSTALL.ps1").unlink()
        with self.assertRaises(updater.UpdaterError):
            updater.apply()



class AutoApplyTests(TempInstallMixin, unittest.TestCase):
    """Décision d'installation automatique."""

    def setUp(self) -> None:
        super().setUp()
        # L'installation automatique n'est plus le mode par défaut.
        updater.set_mode("auto")

    def test_auto_applies_only_when_idle_and_free(self) -> None:
        self.assertEqual(updater.should_auto_apply(), "1.3.0")
        self.assertIsNone(updater.should_auto_apply(idle=10))
        self.assertEqual(updater.should_auto_apply(idle=1000), "1.3.0")

    def test_auto_waits_for_a_collection_to_end(self) -> None:
        with mock.patch.object(
            updater, "blocked_reason", return_value="collecte en cours"
        ):
            self.assertIsNone(updater.should_auto_apply())

    def test_auto_never_runs_in_ask_or_off_mode(self) -> None:
        updater.set_mode("ask")
        self.assertIsNone(updater.should_auto_apply())
        updater.set_mode("off")
        self.assertIsNone(updater.should_auto_apply())

    def test_auto_waits_for_unsaved_settings(self) -> None:
        self.assertEqual(updater.should_auto_apply(idle=1000), "1.3.0")
        updater.set_page_busy(True)
        self.assertIsNone(updater.should_auto_apply(idle=1000))
        self.assertIn("non enregistrés", updater.status()["blocked"] or "")
        updater.set_page_busy(False)
        self.assertEqual(updater.should_auto_apply(idle=1000), "1.3.0")


class LoopTests(unittest.TestCase):
    """La surveillance vérifie le dépôt dès le démarrage, sans attendre le cache."""

    def test_startup_forces_a_check(self) -> None:
        stop = threading.Event()
        stop.set()
        with mock.patch.object(updater, "check") as check:
            updater.auto_update_loop(stop, interval=0.01, active=lambda: True)
        check.assert_called_once_with(force=True)

    def test_startup_check_waits_for_the_interface(self) -> None:
        stop = threading.Event()
        stop.set()
        with mock.patch.object(updater, "check") as check:
            updater.auto_update_loop(stop, interval=0.01, active=lambda: False)
        check.assert_not_called()


class WebWiringTests(unittest.TestCase):
    """Le bandeau et l'API sont branchés dans l'interface et l'installateur."""

    def test_settings_page_shows_the_update_banner(self) -> None:
        html = (WEB_DIR / "settings.html").read_text(encoding="utf-8")
        self.assertIn('id="update-banner"', html)
        self.assertIn('id="update-install"', html)
        self.assertIn('id="update-check"', html)
        script = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        self.assertIn('"/api/update"', script)
        self.assertIn("waitForUpdate", script)
        self.assertIn("renderUpdatePill", script)

    def test_installer_reads_the_shared_version_file(self) -> None:
        version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertTrue(updater.parse_version(version))
        installer = (
            REPO_ROOT / "installer" / "GalliJobs_Search_INSTALL.ps1"
        ).read_text(encoding="utf-8")
        self.assertIn(version, installer)
        self.assertIn("GalliJobs_Search/archive/refs/heads/main.zip", installer)
        self.assertIn('"VERSION",', installer)


if __name__ == "__main__":
    unittest.main()


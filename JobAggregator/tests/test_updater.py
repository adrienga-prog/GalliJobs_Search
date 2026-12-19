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
import update_helper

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
            ("DONE_FILE", state_dir / "update_done.json"),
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
        self.assertFalse(state["applying"])
        # Aucune installation automatique : l'état ne porte pas de mode.
        self.assertNotIn("mode", state)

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

    def test_check_reports_a_version_even_if_the_state_cannot_be_saved(self) -> None:
        """Un disque qui refuse l'écriture ne doit pas cacher la version."""
        with mock.patch.object(
            updater, "_write_json", side_effect=PermissionError(13, "Accès refusé")
        ):
            state = self._check()
        self.assertTrue(state["available"])
        self.assertEqual(state["remote"], "1.3.0")

    def test_write_json_falls_back_to_a_direct_write(self) -> None:
        target = Path(self.temp.name) / "state.json"
        with mock.patch.object(
            Path, "replace", side_effect=PermissionError(13, "Accès refusé")
        ), mock.patch.object(updater.time, "sleep", return_value=None):
            updater._write_json(target, {"a": 1})
        self.assertEqual(
            json.loads(target.read_text(encoding="utf-8")), {"a": 1}
        )

    def test_snooze_hides_the_update(self) -> None:
        self._check()
        self.assertTrue(updater.status()["available"])
        self.assertTrue(updater.snooze()["snoozed"])
        self.assertTrue(updater.status()["snoozed"])

    def test_clear_apply_forgets_a_stale_marker(self) -> None:
        updater._write_json(updater.APPLY_FILE, {"pid": 1, "started_at": 0})
        updater.clear_apply()
        self.assertFalse(updater.APPLY_FILE.exists())
        self.assertFalse(updater.apply_in_progress())

    def test_recent_update_is_reported_once_installed(self) -> None:
        self.assertIsNone(updater.status()["just_updated"])
        updater.mark_done("9.9.9")
        reported = updater.status()["just_updated"]
        self.assertIsNotNone(reported)
        self.assertEqual(reported["version"], "9.9.9")
        # Passé le délai, la page ne l'annonce plus.
        self.assertIsNone(updater.recent_update(max_age=0))

    def test_blocked_reason_reports_a_running_collection(self) -> None:
        with mock.patch.object(
            updater.run_state,
            "lock_holder",
            return_value={"profile": "exemple", "pid": 4321},
        ):
            reason = updater.blocked_reason()
        self.assertIn("collecte", reason)
        self.assertIn("exemple", reason)


class StateLocationTests(unittest.TestCase):
    """L'état des mises à jour appartient à l'installation, pas au profil."""

    def test_state_lives_inside_the_installation(self) -> None:
        self.assertEqual(updater.STATE_FILE.parent, updater.STATE_DIR)
        self.assertEqual(updater.STATE_DIR.name, "update")
        self.assertEqual(updater.STATE_DIR.parent.name, "data")


class UpdateHelperTests(unittest.TestCase):
    """L'installateur est piloté par Python, avec un journal par étape."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.log_file = Path(self.temp.name) / "logs" / "update.log"
        patcher = mock.patch.object(updater, "LOG_FILE", self.log_file)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(
            updater, "DONE_FILE", Path(self.temp.name) / "update_done.json"
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _log(self) -> str:
        return (
            self.log_file.read_text(encoding="utf-8")
            if self.log_file.exists()
            else ""
        )

    def test_netstat_parsing_keeps_only_the_listening_port(self) -> None:
        output = (
            "  TCP    127.0.0.1:8000   0.0.0.0:0   LISTENING   4321\n"
            "  TCP    127.0.0.1:8001   0.0.0.0:0   LISTENING   9999\n"
            "  TCP    127.0.0.1:8000   127.0.0.1:51234   ESTABLISHED   4321\n"
            "  UDP    127.0.0.1:8000   *:*   17\n"
        )
        completed = SimpleNamespace(stdout=output)
        with mock.patch.object(
            update_helper.subprocess, "run", return_value=completed
        ):
            self.assertEqual(update_helper._listening_pids(8000), [4321])

    def test_run_postpones_while_a_collection_runs(self) -> None:
        marker = Path(self.temp.name) / "marker.json"
        marker.write_text("{}", encoding="utf-8")
        with mock.patch.object(
            update_helper, "collection_holder", return_value={"pid": 7}
        ):
            code = update_helper.run(
                Path("installer.ps1"),
                Path(self.temp.name),
                "9.9.9",
                str(marker),
                delay=0,
            )
        self.assertEqual(code, 4)
        self.assertFalse(marker.exists())
        self.assertIn("mise a jour reportee", self._log())

    def test_run_stops_installs_and_relaunches_in_order(self) -> None:
        calls: list[str] = []

        def fake_install(*_args):
            calls.append("install")
            return 0

        def fake_relaunch():
            calls.append("relaunch")
            return True

        with mock.patch.object(
            update_helper, "collection_holder", return_value=None
        ), mock.patch.object(
            update_helper, "preflight", return_value=[]
        ), mock.patch.object(
            update_helper, "stop_interface", side_effect=lambda: calls.append("stop")
        ), mock.patch.object(
            update_helper, "fresh_installer", side_effect=lambda path: path
        ), mock.patch.object(
            update_helper, "pause", return_value=None
        ), mock.patch.object(
            update_helper, "run_installer", side_effect=fake_install
        ), mock.patch.object(
            update_helper, "relaunch", side_effect=fake_relaunch
        ), mock.patch.object(
            update_helper, "wait_listening", return_value=True
        ):
            code = update_helper.run(
                Path("installer.ps1"), Path(self.temp.name), "9.9.9", delay=0
            )
        self.assertEqual(code, 0)
        self.assertEqual(calls, ["stop", "install", "relaunch"])
        self.assertIn("a l'ecoute", self._log())
        # La page annoncera la réussite au redémarrage.
        reported = updater.recent_update()
        self.assertIsNotNone(reported)
        self.assertEqual(reported["version"], "9.9.9")

    def test_run_cancels_when_the_environment_is_not_ready(self) -> None:
        """Sans installateur ni pythonw, l'interface n'est pas arrêtée."""
        stopped: list[str] = []
        with mock.patch.object(
            update_helper, "collection_holder", return_value=None
        ), mock.patch.object(update_helper, "BASE_DIR", Path(self.temp.name)), mock.patch.object(
            update_helper, "pause", return_value=None
        ), mock.patch.object(
            update_helper, "stop_interface", side_effect=lambda: stopped.append("stop")
        ):
            code = update_helper.run(
                Path("installer-absent.ps1"),
                Path(self.temp.name),
                "9.9.9",
                delay=0,
            )
        self.assertEqual(code, 3)
        self.assertEqual(stopped, [])
        self.assertIn("Mise a jour annulee", self._log())

    def test_stop_interface_kills_only_the_listener(self) -> None:
        calls: list[list[str]] = []

        def fake_run(command, **_kwargs):
            calls.append(list(command))
            return SimpleNamespace(returncode=0)

        with mock.patch.object(
            update_helper, "_listening_pids", return_value=[4242]
        ), mock.patch.object(update_helper, "_port_free", return_value=True), mock.patch.object(
            update_helper.subprocess, "run", side_effect=fake_run
        ):
            update_helper.stop_interface()
        self.assertEqual(calls[0][:4], ["taskkill", "/PID", "4242", "/F"])
        # Sans /T : l'arbre contient le processus de mise à jour lui-même.
        self.assertNotIn("/T", calls[0])

    def test_fresh_installer_falls_back_when_the_download_fails(self) -> None:
        fallback = Path(self.temp.name) / "local.ps1"
        with mock.patch.object(
            update_helper.requests,
            "get",
            side_effect=update_helper.requests.RequestException("hors ligne"),
        ):
            self.assertEqual(update_helper.fresh_installer(fallback), fallback)

    def test_ensure_console_never_raises(self) -> None:
        """Sans console (ou handles invalides), l'appel reste sans effet."""
        with mock.patch.object(update_helper, "sys") as fake_sys:
            update_helper.ensure_console()
        self.assertIsNotNone(fake_sys)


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
            ("DONE_FILE", state_dir / "update_done.json"),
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
        def fake_popen(*args, **kwargs):
            # Le lanceur écrit sa première ligne dès qu'il démarre.
            with updater.LOG_FILE.open("a", encoding="utf-8") as handle:
                handle.write("2026-01-01T00:00:00  Mise a jour vers 1.3.0\n")
            return SimpleNamespace(pid=4242)

        updater.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        updater.LOG_FILE.write_text("", encoding="utf-8")
        with mock.patch.object(
            updater.subprocess, "Popen", side_effect=fake_popen
        ) as popen:
            result = updater.apply()
        command = popen.call_args.args[0]
        self.assertIn(str(updater.BASE_DIR / "update_helper.py"), command)
        self.assertIn("--install-dir", command)
        self.assertIn(str(self.install), command)
        self.assertIn("--marker", command)
        self.assertTrue(result["started"])
        marker = json.loads(updater.APPLY_FILE.read_text(encoding="utf-8"))
        self.assertEqual(marker["pid"], 4242)
        self.assertEqual(marker["version"], "1.3.0")
        state = json.loads(updater.STATE_FILE.read_text(encoding="utf-8"))
        self.assertEqual(state["last_attempt_version"], "1.3.0")
        self.assertTrue(updater.apply_in_progress())

    def test_apply_falls_back_to_the_powershell_launcher(self) -> None:
        def fake_popen(*args, **kwargs):
            with updater.LOG_FILE.open("a", encoding="utf-8") as handle:
                handle.write("2026-01-01T00:00:00  Mise a jour vers 1.3.0\n")
            return SimpleNamespace(pid=4243)

        updater.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        updater.LOG_FILE.write_text("", encoding="utf-8")
        # Installation sans update_helper.py (copie ancienne) : lanceur PS.
        with mock.patch.object(updater, "BASE_DIR", Path(self.temp.name)):
            with mock.patch.object(
                updater.subprocess, "Popen", side_effect=fake_popen
            ) as popen:
                updater.apply()
        command = popen.call_args.args[0]
        self.assertEqual(command[0], "powershell.exe")
        self.assertIn("-LogPath", command)

    def test_apply_reports_a_launcher_that_stopped_immediately(self) -> None:
        updater.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        updater.LOG_FILE.write_text("", encoding="utf-8")

        def fake_popen(*args, **kwargs):
            with updater.LOG_FILE.open("a", encoding="utf-8") as handle:
                handle.write(
                    "2026-01-01T00:00:00  Collecte en cours (PID 7) : "
                    "mise a jour reportee.\n"
                )
            return SimpleNamespace(pid=4242)

        with mock.patch.object(updater.subprocess, "Popen", side_effect=fake_popen):
            with mock.patch.object(
                updater.run_state, "pid_alive", return_value=False
            ):
                with self.assertRaises(updater.UpdaterError) as caught:
                    updater.apply()
        self.assertIn("Collecte en cours", str(caught.exception))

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



class LoopTests(unittest.TestCase):
    """La vérification tourne au démarrage puis régulièrement."""

    def test_startup_forces_a_check(self) -> None:
        stop = threading.Event()
        stop.set()
        with mock.patch.object(updater, "check") as check:
            updater.check_loop(stop, interval=0.01, active=lambda: True)
        check.assert_called_once_with(force=True)

    def test_startup_check_waits_for_the_interface(self) -> None:
        stop = threading.Event()
        stop.set()
        with mock.patch.object(updater, "check") as check:
            updater.check_loop(stop, interval=0.01, active=lambda: False)
        check.assert_not_called()


class WebWiringTests(unittest.TestCase):
    """Le bandeau et l'API sont branchés dans l'interface et l'installateur."""

    def test_settings_page_shows_the_update_banner(self) -> None:
        html = (WEB_DIR / "settings.html").read_text(encoding="utf-8")
        self.assertIn('id="update-banner"', html)
        self.assertIn('id="update-install"', html)
        self.assertIn('id="update-check"', html)
        self.assertIn('id="update-success"', html)
        self.assertIn("Ok, je suis content", html)
        # Aucune installation automatique : pas de réglage de mode à l'écran.
        self.assertNotIn('id="update-mode"', html)
        script = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        self.assertIn('"/api/update"', script)
        self.assertIn("waitForUpdate", script)
        self.assertIn("renderUpdatePill", script)
        self.assertIn("announceUpdate", script)
        self.assertIn("announceServerStart", script)
        self.assertIn("just_updated", script)
        self.assertIn("update-dots", script)
        style = (WEB_DIR / "style.css").read_text(encoding="utf-8")
        self.assertIn(".update-dots span", style)
        self.assertNotIn("toggleUpdateMode", script)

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


"""Tests du journal de développement permanent (logdev_temp/).

Lancer : python tests/test_dev_log.py
"""

from __future__ import annotations

import logging
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import debug_log
import dev_log
import webapp


class DevLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name) / "logdev_temp"
        self.file = self.dir / "gallijobs.log"
        for name, value in (
            ("DEV_LOG_DIR", self.dir),
            ("DEV_LOG_FILE", self.file),
        ):
            patcher = mock.patch.object(config, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(dev_log, "_RESOLVED", None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.level = logging.getLogger().level
        self.addCleanup(self._cleanup)

    def _cleanup(self) -> None:
        root = logging.getLogger()
        for handler in list(root.handlers):
            if handler.get_name() == dev_log.HANDLER_NAME:
                root.removeHandler(handler)
                handler.close()
        root.setLevel(self.level)

    def _content(self) -> str:
        target = self.file if self.file.exists() else dev_log.path()
        return target.read_text(encoding="utf-8")

    def test_log_creates_the_folder_and_writes_a_line(self) -> None:
        dev_log.log("bonjour")
        self.assertTrue(self.dir.is_dir())
        self.assertIn("bonjour", self._content())

    def test_setup_is_idempotent_and_receives_records(self) -> None:
        dev_log.setup()
        dev_log.setup()
        names = [handler.get_name() for handler in logging.getLogger().handlers]
        self.assertEqual(names.count(dev_log.HANDLER_NAME), 1)
        logging.getLogger("webapp").info("ligne de test")
        self.assertIn("ligne de test", self._content())

    def test_noisy_libraries_are_filtered_at_debug_level(self) -> None:
        dev_log.setup()
        logging.getLogger("urllib3.connectionpool").debug("bruit technique")
        logging.getLogger("updater").debug("detail utile")
        content = self._content()
        self.assertNotIn("bruit technique", content)
        self.assertIn("detail utile", content)

    def test_falls_back_under_logs_when_the_root_is_not_writable(self) -> None:
        blocked = Path(self.temp.name) / "blocked"
        blocked.write_text("fichier, pas un dossier", encoding="utf-8")
        fallback = Path(self.temp.name) / "logs"
        with mock.patch.object(config, "DEV_LOG_DIR", blocked / "logdev_temp"):
            with mock.patch.object(config, "LOG_DIR", fallback):
                with mock.patch.object(dev_log, "_RESOLVED", None):
                    dev_log.log("repli")
                    resolved = dev_log.path()
        self.assertEqual(resolved, fallback / "dev" / "gallijobs.log")
        self.assertIn("repli", (fallback / "dev" / "gallijobs.log").read_text(encoding="utf-8"))


class DebugLogDownloadTests(unittest.TestCase):
    """La pastille du header télécharge le journal, même s'il n'existe pas."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.log_file = Path(self.temp.name) / "logs" / "debug.log"
        patcher = mock.patch.object(debug_log, "LOG_FILE", self.log_file)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), webapp.SettingsHandler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        host, port = self.server.server_address[:2]
        self.url = f"http://{host}:{port}/debug.log"

    def test_download_creates_the_missing_log(self) -> None:
        # Journal jamais activé : le fichier n'existe pas encore.
        self.assertFalse(self.log_file.exists())

        with urllib.request.urlopen(self.url, timeout=5) as response:
            disposition = response.headers.get("Content-Disposition") or ""
            body = response.read().decode("utf-8")

        self.assertIn("attachment", disposition)
        self.assertIn("galliJobs-debug.log", disposition)
        self.assertIn("Journal de débogage", body)
        self.assertTrue(self.log_file.is_file())


if __name__ == "__main__":
    unittest.main()

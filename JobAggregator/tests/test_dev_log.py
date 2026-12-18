"""Tests du journal de développement permanent (logdev_temp/).

Lancer : python tests/test_dev_log.py
"""

from __future__ import annotations

import logging
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import dev_log


class DevLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name) / "logdev_temp"
        self.level = logging.getLogger().level
        self.addCleanup(self._cleanup)

    def _cleanup(self) -> None:
        root = logging.getLogger()
        for handler in list(root.handlers):
            if handler.get_name() == dev_log.HANDLER_NAME:
                root.removeHandler(handler)
                handler.close()
        root.setLevel(self.level)

    def test_log_creates_the_folder_and_writes_a_line(self) -> None:
        dev_log.log("bonjour")
        content = config.DEV_LOG_FILE.read_text(encoding="utf-8")
        self.assertIn("bonjour", content)

    def test_setup_is_idempotent_and_receives_records(self) -> None:
        dev_log.setup()
        dev_log.setup()
        names = [handler.get_name() for handler in logging.getLogger().handlers]
        self.assertEqual(names.count(dev_log.HANDLER_NAME), 1)
        logging.getLogger("webapp").info("ligne de test")
        self.assertIn("ligne de test", config.DEV_LOG_FILE.read_text(encoding="utf-8"))

    def test_noisy_libraries_are_filtered_at_debug_level(self) -> None:
        dev_log.setup()
        logging.getLogger("urllib3.connectionpool").debug("bruit technique")
        logging.getLogger("updater").debug("detail utile")
        content = config.DEV_LOG_FILE.read_text(encoding="utf-8")
        self.assertNotIn("bruit technique", content)
        self.assertIn("detail utile", content)


if __name__ == "__main__":
    unittest.main()

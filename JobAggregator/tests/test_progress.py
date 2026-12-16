"""Tests de l'indicateur d'étape publié par main.py (fichier de progression)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main


class ProgressFileTests(unittest.TestCase):
    def test_report_writes_step(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "progress.json"
            main._report_progress(path, 3, 8, "Filtrage métier")
            data = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(
            data,
            {"step": 3, "total": 8, "label": "Filtrage métier", "done": False},
        )

    def test_report_done(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "progress.json"
            main._report_progress(path, 8, 8, "Terminé", done=True)
            data = json.loads(path.read_text(encoding="utf-8"))

        self.assertTrue(data["done"])

    def test_without_path_does_nothing(self) -> None:
        main._report_progress(None, 1, 8, "Collecte des offres")

    def test_environment_path(self) -> None:
        target = str(Path(tempfile.gettempdir()) / "progress.json")
        with mock.patch.dict(os.environ, {main.PROGRESS_ENV: target}):
            self.assertEqual(main._progress_file(), Path(target))
        with mock.patch.dict(os.environ, {main.PROGRESS_ENV: ""}):
            self.assertEqual(
                main._progress_file(),
                main.config.DATA_DIR / "webapp_progress.json",
            )


if __name__ == "__main__":
    unittest.main()

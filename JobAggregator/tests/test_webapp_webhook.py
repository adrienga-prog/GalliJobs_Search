"""Tests du signalement d'un webhook Discord partagé entre profils."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import webapp

WEBHOOK_A = "https://discord.com/api/webhooks/111111111111111111/jeton-a"
WEBHOOK_B = "https://discord.com/api/webhooks/222222222222222222/jeton-b"


class SharedWebhookTests(unittest.TestCase):
    """L'interface signale les profils branchés sur le même salon."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._profiles = Path(self._tmp.name) / "profiles"
        for name in ("archviz", "jeux-video", "drone"):
            (self._profiles / name).mkdir(parents=True)
        self._patches = [
            mock.patch.object(config, "PROFILES_DIR", self._profiles),
            mock.patch.object(config, "PROFILE_DIR", self._profiles / "archviz"),
            mock.patch.object(config, "PROFILE_NAME", "archviz"),
            mock.patch.object(
                config,
                "DISCORD_WEBHOOK_FILE",
                self._profiles / "archviz" / "discord_webhook.txt",
            ),
        ]
        for patch in self._patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self._patches):
            patch.stop()
        self._tmp.cleanup()

    def _write(self, profile: str, url: str) -> None:
        (self._profiles / profile / "discord_webhook.txt").write_text(
            url + "\n", encoding="utf-8"
        )

    def test_distinct_webhooks_report_no_conflict(self) -> None:
        self._write("archviz", WEBHOOK_A)
        self._write("jeux-video", WEBHOOK_B)
        self.assertEqual(webapp._shared_webhook_profiles(), [])

    def test_shared_webhook_is_reported(self) -> None:
        self._write("archviz", WEBHOOK_A)
        self._write("jeux-video", WEBHOOK_A)
        self._write("drone", WEBHOOK_B)
        self.assertEqual(webapp._shared_webhook_profiles(), ["jeux-video"])

    def test_profile_without_webhook_reports_nothing(self) -> None:
        self._write("jeux-video", WEBHOOK_A)
        self.assertEqual(webapp._shared_webhook_profiles(), [])


if __name__ == "__main__":
    unittest.main()

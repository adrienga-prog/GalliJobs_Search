"""Tests du cookie APEC côté interface (lecture du fichier commun).

Lancer : python tests/test_webapp_apec_cookie.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import webapp


class ApecCookieUiTests(unittest.TestCase):
    def test_read_cookie_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "apec_cookie.txt"
            with mock.patch.object(config, "APEC_COOKIE_FILE", path):
                self.assertEqual(webapp._read_apec_cookie(), "")

                path.write_text("datadome=abc123\n", encoding="utf-8")

                self.assertEqual(webapp._read_apec_cookie(), "datadome=abc123")

    def test_save_writes_cookie_outside_settings_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            profile = base / "archviz"
            profile.mkdir()
            settings_file = profile / "settings.json"
            cookie_file = base / "apec_cookie.txt"
            payload = {
                "search": {
                    "sites": ["apec"],
                    "search_terms": ["3D"],
                    "location": "France",
                    "country_indeed": "france",
                    "geo_exclusions": ["dom_tom", "corse"],
                },
                "filters": {
                    "title_keywords": ["3D"],
                    "contract_types": ["cdi"],
                    "work_durations": ["fulltime"],
                    "remote_modes": ["none"],
                },
                "scoring": {},
                "discord": {"webhook_url": ""},
                "apec_cookie": "datadome=abc123",
            }

            with (
                mock.patch.object(config, "PROFILE_DIR", profile),
                mock.patch.object(config, "SETTINGS_FILE", settings_file),
                mock.patch.object(
                    config, "DISCORD_WEBHOOK_FILE", profile / "discord_webhook.txt"
                ),
                mock.patch.object(config, "APEC_COOKIE_FILE", cookie_file),
                mock.patch.object(
                    webapp.scheduling, "load", return_value={"interval_hours": 2}
                ),
                mock.patch.object(
                    webapp.scheduling, "tasks_status", return_value=[]
                ),
            ):
                saved, errors = webapp.save_settings(payload)
                payload_without_cookie = {
                    key: value for key, value in payload.items() if key != "apec_cookie"
                }
                saved_again, errors_again = webapp.save_settings(
                    payload_without_cookie
                )

            self.assertEqual(errors, [])
            self.assertIsNotNone(saved)
            assert saved is not None
            self.assertEqual(saved["apec_cookie"], "datadome=abc123")
            self.assertEqual(saved["search"]["geo_exclusions"], ["dom_tom", "corse"])
            self.assertEqual(errors_again, [])
            self.assertIsNotNone(saved_again)
            assert saved_again is not None
            # Sans le champ dans le payload (nouvelle interface), le fichier de
            # secours existant ne doit pas être supprimé.
            self.assertEqual(saved_again["apec_cookie"], "datadome=abc123")
            self.assertEqual(
                cookie_file.read_text(encoding="utf-8"), "datadome=abc123\n"
            )
            written = json.loads(settings_file.read_text(encoding="utf-8"))
            self.assertNotIn("apec_cookie", written)
            self.assertEqual(
                written["search"]["geo_exclusions"], ["dom_tom", "corse"]
            )


    def test_save_rejects_four_geo_exclusions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            profile = base / "archviz"
            profile.mkdir()
            settings_file = profile / "settings.json"
            payload = {
                "search": {
                    "sites": ["apec"],
                    "search_terms": ["3D"],
                    "location": "France",
                    "country_indeed": "france",
                    "geo_exclusions": [
                        "dom_tom",
                        "metropole",
                        "corse",
                        "international",
                    ],
                },
                "filters": {
                    "title_keywords": ["3D"],
                    "contract_types": ["cdi"],
                    "work_durations": ["fulltime"],
                    "remote_modes": ["none"],
                },
                "scoring": {},
                "discord": {"webhook_url": ""},
            }
            with (
                mock.patch.object(config, "PROFILE_DIR", profile),
                mock.patch.object(config, "SETTINGS_FILE", settings_file),
                mock.patch.object(
                    config, "DISCORD_WEBHOOK_FILE", profile / "discord_webhook.txt"
                ),
                mock.patch.object(
                    config, "APEC_COOKIE_FILE", base / "apec_cookie.txt"
                ),
                mock.patch.object(
                    webapp.scheduling, "load", return_value={"interval_hours": 2}
                ),
                mock.patch.object(
                    webapp.scheduling, "tasks_status", return_value=[]
                ),
            ):
                saved, errors = webapp.save_settings(payload)

            self.assertIsNone(saved)
            self.assertTrue(
                any("trois exclusions" in error.lower() for error in errors)
            )
            self.assertFalse(settings_file.exists())


if __name__ == "__main__":
    unittest.main()

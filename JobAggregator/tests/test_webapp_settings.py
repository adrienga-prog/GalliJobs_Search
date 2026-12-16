"""Tests de l'enregistrement des réglages de filtrage.

Lancer : python tests/test_webapp_settings.py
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


def make_payload(*, title_keywords: list[str], filter_with_search_terms: bool) -> dict:
    """Payload minimal valide pour save_settings()."""
    return {
        "search": {
            "sites": ["apec"],
            "search_terms": ["3D"],
            "location": "France",
            "country_indeed": "france",
        },
        "filters": {
            "title_keywords": title_keywords,
            "filter_with_search_terms": filter_with_search_terms,
            "contract_types": ["cdi"],
            "work_durations": ["fulltime"],
            "remote_modes": ["none"],
        },
        "scoring": {},
        "discord": {"webhook_url": ""},
    }


class FilterSettingsTests(unittest.TestCase):
    def _save(self, payload: dict) -> tuple[dict, dict, dict | None, list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            profile = base / "archviz"
            profile.mkdir()
            settings_file = profile / "settings.json"
            france_travail_file = base / "france_travail.json"
            with (
                mock.patch.object(config, "PROFILE_DIR", profile),
                mock.patch.object(config, "SETTINGS_FILE", settings_file),
                mock.patch.object(
                    config,
                    "FRANCE_TRAVAIL_CREDENTIALS_FILE",
                    france_travail_file,
                ),
                mock.patch.object(config, "FRANCE_TRAVAIL_CLIENT_ID", ""),
                mock.patch.object(config, "FRANCE_TRAVAIL_CLIENT_SECRET", ""),
                mock.patch.object(
                    config,
                    "DISCORD_WEBHOOK_FILE",
                    profile / "discord_webhook.txt",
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
                written = (
                    json.loads(settings_file.read_text(encoding="utf-8"))
                    if settings_file.exists()
                    else {}
                )
                france_travail = (
                    json.loads(
                        france_travail_file.read_text(encoding="utf-8")
                    )
                    if france_travail_file.exists()
                    else {}
                )
        return written, france_travail, saved, errors

    def test_empty_keywords_accepted_when_search_terms_are_used(self) -> None:
        written, _, saved, errors = self._save(
            make_payload(title_keywords=[], filter_with_search_terms=True)
        )

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        assert saved is not None
        self.assertTrue(saved["filters"]["filter_with_search_terms"])
        self.assertEqual(saved["filters"]["title_keywords"], [])
        self.assertTrue(written["filters"]["filter_with_search_terms"])

    def test_empty_keywords_rejected_when_search_terms_are_not_used(self) -> None:
        written, _, saved, errors = self._save(
            make_payload(title_keywords=[], filter_with_search_terms=False)
        )

        self.assertIsNone(saved)
        self.assertEqual(written, {})
        self.assertTrue(
            any("mot-clé autorisé" in error.lower() for error in errors)
        )

    def test_france_travail_credentials_are_stored_outside_settings(self) -> None:
        payload = make_payload(
            title_keywords=[], filter_with_search_terms=True
        )
        payload["france_travail"] = {
            "client_id": "client-id",
            "client_secret": "client-secret",
        }
        written, france_travail, saved, errors = self._save(payload)

        self.assertEqual(errors, [])
        self.assertEqual(
            france_travail,
            {"client_id": "client-id", "client_secret": "client-secret"},
        )
        self.assertNotIn("france_travail", written)
        assert saved is not None
        self.assertEqual(saved["france_travail"]["client_id"], "client-id")
        self.assertTrue(saved["france_travail"]["client_secret_configured"])
        self.assertNotIn("client_secret", saved["france_travail"])


if __name__ == "__main__":
    unittest.main()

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


def make_payload(*, title_keywords: list[str]) -> dict:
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
            "contract_types": ["cdi"],
            "work_durations": ["fulltime"],
            "remote_modes": ["none"],
        },
        "scoring": {},
        "discord": {"webhook_url": ""},
    }


class FilterSettingsTests(unittest.TestCase):
    def _save(self, payload: dict) -> tuple[dict, dict | None, list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            profile = base / "archviz"
            profile.mkdir()
            settings_file = profile / "settings.json"
            with (
                mock.patch.object(config, "PROFILE_DIR", profile),
                mock.patch.object(config, "SETTINGS_FILE", settings_file),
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
        return written, saved, errors

    def test_empty_keywords_are_accepted(self) -> None:
        written, saved, errors = self._save(
            make_payload(title_keywords=[])
        )

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        assert saved is not None
        self.assertEqual(saved["filters"]["title_keywords"], [])
        self.assertNotIn("filter_with_search_terms", written["filters"])

    def test_legacy_search_terms_option_is_ignored_and_removed(self) -> None:
        payload = make_payload(title_keywords=[])
        payload["filters"]["filter_with_search_terms"] = False
        written, saved, errors = self._save(payload)

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        self.assertNotIn("filter_with_search_terms", written["filters"])

    def test_whole_expressions_option_is_saved(self) -> None:
        payload = make_payload(title_keywords=[])
        payload["filters"]["whole_expressions"] = {"title_keywords": True}
        payload["scoring"]["whole_expressions"] = {"title_penalty_scores": True}

        written, saved, errors = self._save(payload)

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        self.assertEqual(
            written["filters"]["whole_expressions"],
            {
                "title_keywords": True,
                "description_keywords": False,
                "reject_keywords": False,
                "description_reject_keywords": False,
            },
        )
        self.assertEqual(
            written["scoring"]["whole_expressions"],
            {
                "title_scores": False,
                "description_scores": False,
                "title_penalty_scores": True,
                "description_penalty_scores": False,
            },
        )

    def test_whole_expressions_defaults_to_false(self) -> None:
        written, saved, errors = self._save(make_payload(title_keywords=[]))

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        self.assertFalse(any(written["filters"]["whole_expressions"].values()))
        self.assertFalse(any(written["scoring"]["whole_expressions"].values()))

    def test_whole_expressions_boolean_applies_to_every_field(self) -> None:
        # Un réglage enregistré sous forme de simple booléen (ou envoyé ainsi)
        # vaut pour les quatre champs du bloc.
        payload = make_payload(title_keywords=[])
        payload["filters"]["whole_expressions"] = True

        written, saved, errors = self._save(payload)

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        self.assertTrue(all(written["filters"]["whole_expressions"].values()))

    def test_collect_settings_fall_back_to_the_defaults(self) -> None:
        # Le formulaire n'envoie plus le délai ni les offres max : le serveur
        # applique ses valeurs par défaut (3 s / 30 offres).
        payload = make_payload(title_keywords=[])
        payload["search"].pop("search_delay_seconds", None)
        payload["search"].pop("results_wanted", None)

        written, saved, errors = self._save(payload)

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        self.assertEqual(written["search"]["search_delay_seconds"], 3.0)
        self.assertEqual(written["search"]["results_wanted"], 30)

    def test_missing_country_is_deduced_from_the_location(self) -> None:
        # Un client API peut n'envoyer que la localisation : le pays en découle
        # (France par défaut).
        for location, expected in (
            ("Berlin, Allemagne", "germany"),
            ("Paris, Belgique", "belgium"),
            ("Paris", "france"),
        ):
            with self.subTest(location=location):
                payload = make_payload(title_keywords=[])
                del payload["search"]["country_indeed"]
                payload["search"]["location"] = location

                written, saved, errors = self._save(payload)

                self.assertEqual(errors, [])
                self.assertIsNotNone(saved)
                self.assertEqual(written["search"]["country_indeed"], expected)

    def test_empty_country_is_deduced_from_the_location(self) -> None:
        # Une valeur vide est traitée comme une clé absente.
        payload = make_payload(title_keywords=[])
        payload["search"]["location"] = "Berlin, Allemagne"
        payload["search"]["country_indeed"] = ""

        written, saved, errors = self._save(payload)

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        self.assertEqual(written["search"]["country_indeed"], "germany")

    def test_missing_location_takes_the_country_label(self) -> None:
        # L'interface n'a qu'un menu de pays : sans localisation, le serveur
        # reprend le libellé du pays choisi (« germany » -> « Allemagne »).
        payload = make_payload(title_keywords=[])
        payload["search"]["country_indeed"] = "germany"
        del payload["search"]["location"]

        written, saved, errors = self._save(payload)

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        self.assertEqual(written["search"]["location"], "Allemagne")
        self.assertEqual(written["search"]["country_indeed"], "germany")

    def test_missing_location_and_country_is_refused(self) -> None:
        payload = make_payload(title_keywords=[])
        payload["search"]["country_indeed"] = ""
        del payload["search"]["location"]

        _, saved, errors = self._save(payload)

        self.assertIsNone(saved)
        self.assertTrue(errors)

    def test_explicit_country_still_wins(self) -> None:
        payload = make_payload(title_keywords=[])
        payload["search"]["location"] = "Paris"
        payload["search"]["country_indeed"] = "Switzerland"

        written, saved, errors = self._save(payload)

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        self.assertEqual(written["search"]["country_indeed"], "switzerland")

    def test_unknown_explicit_country_is_refused(self) -> None:
        payload = make_payload(title_keywords=[])
        payload["search"]["country_indeed"] = "zzz"

        _, saved, errors = self._save(payload)

        self.assertIsNone(saved)
        self.assertTrue(errors)

    def test_split_penalty_lists_are_saved(self) -> None:
        payload = make_payload(title_keywords=[])
        payload["scoring"] = {
            "title_scores": "boulanger: 50",
            "description_scores": "fournil: 10",
            "title_penalty_scores": "Vente: -20",
            "description_penalty_scores": "Surgele: -25",
        }

        written, saved, errors = self._save(payload)

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        self.assertEqual(
            written["scoring"],
            {
                "title_scores": {"boulanger": 50},
                "description_scores": {"fournil": 10},
                "title_penalty_scores": {"vente": -20},
                "description_penalty_scores": {"surgele": -25},
                "whole_expressions": {
                    "title_scores": False,
                    "description_scores": False,
                    "title_penalty_scores": False,
                    "description_penalty_scores": False,
                },
            },
        )

    def test_legacy_penalty_list_is_split_in_both_fields(self) -> None:
        payload = make_payload(title_keywords=[])
        payload["scoring"] = {"penalty_scores": {"vente": -20}}

        written, saved, errors = self._save(payload)

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        self.assertEqual(
            written["scoring"]["title_penalty_scores"], {"vente": -20}
        )
        self.assertEqual(
            written["scoring"]["description_penalty_scores"], {"vente": -20}
        )
        self.assertNotIn("penalty_scores", written["scoring"])

    def test_penalty_lines_without_colon_are_saved(self) -> None:
        # Saisie telle qu'elle apparaît dans l'explication du scoring
        # (« Contrôle de police −30 ») : elle était ignorée et les deux blocs
        # de malus se vidaient à l'enregistrement.
        payload = make_payload(title_keywords=[])
        payload["scoring"] = {
            "title_scores": "boulanger: 50",
            "description_scores": "fournil: 10",
            "title_penalty_scores": "Contrôle de police \u221230",
            "description_penalty_scores": "Surgele -25",
        }

        written, saved, errors = self._save(payload)

        self.assertEqual(errors, [])
        self.assertIsNotNone(saved)
        assert saved is not None
        self.assertEqual(
            saved["scoring"]["title_penalty_scores"],
            {"controle de police": -30},
        )
        self.assertEqual(
            saved["scoring"]["description_penalty_scores"], {"surgele": -25}
        )
        self.assertEqual(
            written["scoring"]["title_penalty_scores"],
            {"controle de police": -30},
        )

    def test_unreadable_score_line_is_refused_instead_of_being_dropped(self) -> None:
        payload = make_payload(title_keywords=[])
        payload["scoring"] = {
            "title_scores": "boulanger: 50",
            "title_penalty_scores": "vente: beaucoup",
        }

        written, saved, errors = self._save(payload)

        self.assertIsNone(saved)
        self.assertEqual(written, {})
        self.assertEqual(len(errors), 1)
        self.assertIn("Malus dans le titre", errors[0])
        self.assertIn("vente: beaucoup", errors[0])


if __name__ == "__main__":
    unittest.main()

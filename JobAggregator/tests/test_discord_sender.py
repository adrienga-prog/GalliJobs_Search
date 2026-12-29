"""Tests de la sélection des offres envoyées sur Discord (sans envoi)."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

import config
import discord_sender
from unittest import mock


def make_jobs(statuses: list[str], scores: Sequence[int | float]) -> pd.DataFrame:
    """DataFrame d'offres minimal pour les tests de sélection et d'embeds.

    ``scores`` accepte des entiers comme des flottants (dont ``float("nan")``
    pour simuler un score absent dans le CSV relu par pandas).
    """
    return pd.DataFrame(
        {
            "title": [f"Offre {index}" for index in range(len(statuses))],
            "company": ["Entreprise"] * len(statuses),
            "location": ["Paris"] * len(statuses),
            "job_url": [f"https://exemple.test/{index}" for index in range(len(statuses))],
            "seen_status": statuses,
            "score": scores,
        }
    )


class SelectNewJobsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._score = config.DISCORD_MIN_SCORE
        config.DISCORD_MIN_SCORE = 30

    def tearDown(self) -> None:
        config.DISCORD_MIN_SCORE = self._score

    def test_all_new_jobs_are_selected(self) -> None:
        jobs = make_jobs(["nouvelle"] * 60, [40] * 60)
        self.assertEqual(len(discord_sender.select_new_jobs(jobs)), 60)

    def test_seen_jobs_are_ignored(self) -> None:
        jobs = make_jobs(["nouvelle", "deja_vue", "repostee"], [40, 40, 40])
        selected = discord_sender.select_new_jobs(jobs)
        self.assertEqual(len(selected), 2)
        self.assertNotIn("deja_vue", selected["seen_status"].tolist())

    def test_min_score_still_applies(self) -> None:
        jobs = make_jobs(["nouvelle", "nouvelle"], [40, 10])
        selected = discord_sender.select_new_jobs(jobs)
        self.assertEqual(len(selected), 1)
        self.assertEqual(int(selected.iloc[0]["score"]), 40)

    def test_sorted_by_score(self) -> None:
        jobs = make_jobs(["nouvelle"] * 3, [35, 90, 60])
        scores = discord_sender.select_new_jobs(jobs)["score"].tolist()
        self.assertEqual(scores, [90, 60, 35])


class ScoreValueTests(unittest.TestCase):
    def test_score_value_handles_missing_and_invalid_values(self) -> None:
        self.assertEqual(discord_sender.score_value(None), 0)
        self.assertEqual(discord_sender.score_value(float("nan")), 0)
        self.assertEqual(discord_sender.score_value(""), 0)
        self.assertEqual(discord_sender.score_value("abc"), 0)

    def test_score_value_converts_numbers_and_numeric_text(self) -> None:
        self.assertEqual(discord_sender.score_value(60), 60)
        self.assertEqual(discord_sender.score_value(60.0), 60)
        self.assertEqual(discord_sender.score_value("60.0"), 60)

    def test_build_embeds_without_score(self) -> None:
        jobs = make_jobs(["nouvelle"], [float("nan")])
        embeds = discord_sender.build_embeds(jobs.iloc[0])
        self.assertEqual(len(embeds), 1)
        self.assertIn("**Score** : 0/100", embeds[0]["description"])
        self.assertEqual(embeds[0]["color"], discord_sender.COLOR_LOW)

    def test_build_embeds_score_color(self) -> None:
        jobs = make_jobs(["nouvelle"], [120])
        embeds = discord_sender.build_embeds(jobs.iloc[0])
        self.assertIn("**Score** : 75/100", embeds[0]["description"])
        self.assertEqual(embeds[0]["color"], discord_sender.COLOR_HIGH)


class WebhookIdTests(unittest.TestCase):
    """L'identifiant du webhook est journalisé, jamais son jeton."""

    def test_webhook_id_is_extracted(self) -> None:
        url = "https://discord.com/api/webhooks/1582070832060964969/jeton-secret"
        self.assertEqual(discord_sender.webhook_id(url), "1582070832060964969")
        self.assertEqual(discord_sender.webhook_id("https://exemple.test/hook"), "")
        self.assertEqual(discord_sender.webhook_id(None), "")

    def test_load_logs_the_id_without_the_token(self) -> None:
        url = "https://discord.com/api/webhooks/1582070832060964969/jeton-secret"
        with mock.patch.dict("os.environ", {"DISCORD_WEBHOOK_URL": url}):
            with self.assertLogs("discord_sender", level="INFO") as captured:
                self.assertEqual(discord_sender.load_webhook_url(), url)
        joined = " ".join(captured.output)
        self.assertIn("id 1582070832060964969", joined)
        self.assertNotIn("jeton-secret", joined)


class EmbedFooterTests(unittest.TestCase):
    def test_footer_names_the_profile(self) -> None:
        jobs = make_jobs(["nouvelle"], [60])
        row = jobs.iloc[0].copy()
        row["date_posted"] = "2026-12-26"
        with mock.patch.object(config, "PROFILE_NAME", "jeux-video"):
            embeds = discord_sender.build_embeds(row)
        footer = embeds[0]["footer"]["text"]
        self.assertIn("profil jeux-video", footer)
        self.assertIn("publiée le 2026-12-26", footer)
        self.assertTrue(footer.startswith("JobSpy"))


class RemoteTextTests(unittest.TestCase):
    """Affichage du télétravail, aligné sur la détection du filtre métier."""

    def test_remote_text(self) -> None:
        self.assertEqual(
            discord_sender.remote_text(pd.Series({"work_from_home_type": "Remote"})),
            "Oui",
        )
        self.assertEqual(
            discord_sender.remote_text(pd.Series({"work_from_home_type": "Hybride"})),
            "Partiel",
        )
        self.assertEqual(
            discord_sender.remote_text(
                pd.Series(
                    {
                        "description": "Stage intégralement en télétravail.",
                        "is_remote": False,
                    }
                )
            ),
            "Oui",
        )
        self.assertEqual(
            discord_sender.remote_text(pd.Series({"is_remote": False})), "Non"
        )
        self.assertEqual(discord_sender.remote_text(pd.Series({"title": "Graphiste"})), "NC")


class SendNewJobsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._min_score = config.DISCORD_MIN_SCORE
        self._delay = config.DISCORD_DELAY_SECONDS
        config.DISCORD_MIN_SCORE = 30
        config.DISCORD_DELAY_SECONDS = 0.0

    def tearDown(self) -> None:
        config.DISCORD_MIN_SCORE = self._min_score
        config.DISCORD_DELAY_SECONDS = self._delay

    def test_successful_send_writes_info_activity(self) -> None:
        jobs = make_jobs(["nouvelle"], [60])
        with mock.patch.object(
            discord_sender, "load_webhook_url", return_value="https://discord.com/api/webhooks/test"
        ), mock.patch.object(
            discord_sender, "post_payload", return_value=True
        ), mock.patch.object(
            discord_sender.activity, "record"
        ) as record:
            ok, sent, failed = discord_sender.send_new_jobs(jobs)

        self.assertTrue(ok)
        self.assertEqual((sent, failed), (1, 0))
        record.assert_called_once()
        args, kwargs = record.call_args
        self.assertEqual(args[0], "INFO")
        self.assertEqual(args[1], "discord")
        self.assertIn("Offre 0", args[2])
        self.assertEqual(kwargs["profile"], config.PROFILE_NAME)


if __name__ == "__main__":
    unittest.main()

"""Tests du générateur de barème (scoring généraliste, défauts vides)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

import scoring


class DefaultsTests(unittest.TestCase):
    def test_defaults_are_empty(self) -> None:
        self.assertEqual(scoring.DEFAULT_TITLE_SCORES, {})
        self.assertEqual(scoring.DEFAULT_DESCRIPTION_SCORES, {})
        self.assertEqual(scoring.DEFAULT_PENALTY_SCORES, {})
        self.assertEqual(
            scoring.default_settings(),
            {"title_scores": {}, "description_scores": {}, "penalty_scores": {}},
        )

    def test_clean_scores_accepts_empty(self) -> None:
        self.assertEqual(scoring._clean_scores(None, {}), {})
        self.assertEqual(scoring._clean_scores({}, {}), {})
        self.assertEqual(scoring._clean_scores("sans deux-points", {}), {})


class GeneratorTests(unittest.TestCase):
    def test_single_word(self) -> None:
        generated = scoring.generate_from_terms(["ménage"])
        self.assertEqual(generated["title_scores"], {"menage": 50})
        self.assertEqual(generated["description_scores"], {"menage": 15})

    def test_multi_word_adds_significant_words(self) -> None:
        generated = scoring.generate_from_terms(["femme de ménage"])
        title = generated["title_scores"]
        self.assertEqual(title["femme de menage"], 50)
        self.assertEqual(title["femme"], 25)
        self.assertEqual(title["menage"], 25)
        self.assertNotIn("de", title)
        description = generated["description_scores"]
        self.assertEqual(description["femme de menage"], 15)
        self.assertEqual(description["menage"], 10)

    def test_trailing_contract_tokens_removed(self) -> None:
        generated = scoring.generate_from_terms(["Employé de ménage H/F"])
        self.assertIn("employe de menage", generated["title_scores"])
        self.assertNotIn("h f", generated["title_scores"])

    def test_plural_adds_singular(self) -> None:
        generated = scoring.generate_from_terms(["nettoyages"])
        self.assertIn("nettoyage", generated["title_scores"])

    def test_ignores_empty_and_stopwords(self) -> None:
        empty = {"title_scores": {}, "description_scores": {}}
        self.assertEqual(scoring.generate_from_terms([]), empty)
        self.assertEqual(scoring.generate_from_terms(["  "]), empty)
        self.assertEqual(scoring.generate_from_terms(["de la"]), empty)

    def test_scores_are_sorted(self) -> None:
        generated = scoring.generate_from_terms(["agent de nettoyage", "nettoyage"])
        points = list(generated["title_scores"].values())
        self.assertEqual(points, sorted(points, reverse=True))

    def test_keywords_from_terms(self) -> None:
        keywords = scoring.generate_keywords_from_terms(
            ["femme de ménage", "technicien de surface"]
        )
        self.assertIn("femme de menage", keywords)
        self.assertIn("technicien de surface", keywords)
        self.assertNotIn("de", keywords)

    def test_short_acronyms_are_kept(self) -> None:
        keywords = scoring.generate_keywords_from_terms(["3D Artist", "Artiste 3D"])
        self.assertIn("3d artist", keywords)
        self.assertIn("3d", keywords)

    def test_word_plural_adds_its_singular(self) -> None:
        keywords = scoring.generate_keywords_from_terms(["storyboards 3d"])
        self.assertIn("storyboard", keywords)


class GeneratedBaremeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = (
            scoring.TITLE_SCORES,
            scoring.DESCRIPTION_SCORES,
            scoring.NEGATIVE_SCORES,
        )

    def tearDown(self) -> None:
        (
            scoring.TITLE_SCORES,
            scoring.DESCRIPTION_SCORES,
            scoring.NEGATIVE_SCORES,
        ) = self._saved

    def _apply(self, terms: list[str]) -> None:
        generated = scoring.generate_from_terms(terms)
        scoring.TITLE_SCORES = generated["title_scores"]
        scoring.DESCRIPTION_SCORES = generated["description_scores"]
        scoring.NEGATIVE_SCORES = {}

    def test_matching_offer_is_scored(self) -> None:
        self._apply(["femme de ménage", "technicien de surface"])
        score, detail = scoring.evaluate_score(
            pd.Series(
                {
                    "title": "Femme de ménage H/F",
                    "description": "Entretien des locaux et ménage des bureaux.",
                }
            )
        )
        self.assertGreaterEqual(score, 30)
        self.assertIn("femme de menage", detail)

    def test_unrelated_offer_scores_zero(self) -> None:
        self._apply(["femme de ménage"])
        score, detail = scoring.evaluate_score(
            pd.Series(
                {"title": "Développeur Python", "description": "Backend Django."}
            )
        )
        self.assertEqual(score, 0)
        self.assertEqual(detail, "aucun mot-clé")


class ExtraKeywordsTests(unittest.TestCase):
    """Mots-clés venus du lexique métier et des offres déjà collectées."""

    def test_extra_title_scores_below_the_user_terms(self) -> None:
        generated = scoring.generate_from_terms(
            ["livreur"], extra_title=["chauffeur livreur"]
        )
        title = generated["title_scores"]
        self.assertEqual(title["livreur"], scoring.TITLE_TERM_SCORE)
        self.assertEqual(title["chauffeur livreur"], scoring.TITLE_WORD_SCORE)

    def test_extra_never_outscores_the_user_terms(self) -> None:
        generated = scoring.generate_from_terms(
            ["livreur"], extra_title=["livreur", "Livreur"]
        )
        self.assertEqual(
            generated["title_scores"]["livreur"], scoring.TITLE_TERM_SCORE
        )

    def test_extra_description_keywords_stay_in_description(self) -> None:
        generated = scoring.generate_from_terms(
            ["livreur"], extra_description=["permis b"]
        )
        self.assertEqual(
            generated["description_scores"]["permis b"], scoring.DESCRIPTION_WORD_SCORE
        )
        self.assertNotIn("permis b", generated["title_scores"])

    def test_extra_keywords_are_normalized(self) -> None:
        generated = scoring.generate_from_terms(
            ["livreur"], extra_title=["Chauffeur  Poids-Lourd"]
        )
        self.assertIn("chauffeur poids lourd", generated["title_scores"])

    def test_extra_accepts_nothing(self) -> None:
        self.assertEqual(
            scoring.generate_from_terms(["livreur"], None, None),
            scoring.generate_from_terms(["livreur"]),
        )

    def test_extra_short_word_is_ignored(self) -> None:
        # « c# » du lexique devenait « c » après normalisation : un mot-clé
        # d'une seule lettre marquait alors toutes les annonces. Les sigles
        # connus (« 3d », « ue5 ») restent acceptés.
        generated = scoring.generate_from_terms(
            ["livreur"], extra_description=["c#", "3d", "ue5"]
        )
        description = generated["description_scores"]
        self.assertNotIn("c", description)
        self.assertIn("3d", description)
        self.assertIn("ue5", description)

    def test_extra_never_adds_penalty_scores(self) -> None:
        generated = scoring.generate_from_terms(
            ["livreur"], extra_title=["chef d equipe"], extra_description=["adr"]
        )
        self.assertEqual(set(generated), {"title_scores", "description_scores"})


if __name__ == "__main__":
    unittest.main()

"""Tests du générateur de barème (scoring généraliste, défauts vides)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

import scoring


class DefaultsTests(unittest.TestCase):
    def test_defaults_are_empty(self) -> None:
        self.assertEqual(scoring.DEFAULT_TITLE_SCORES, {})
        self.assertEqual(scoring.DEFAULT_DESCRIPTION_SCORES, {})
        self.assertEqual(scoring.DEFAULT_TITLE_PENALTY_SCORES, {})
        self.assertEqual(scoring.DEFAULT_DESCRIPTION_PENALTY_SCORES, {})
        self.assertEqual(
            scoring.default_settings(),
            {
                "title_scores": {},
                "description_scores": {},
                "title_penalty_scores": {},
                "description_penalty_scores": {},
                "whole_expressions": {
                    "title_scores": False,
                    "description_scores": False,
                    "title_penalty_scores": False,
                    "description_penalty_scores": False,
                },
            },
        )

    def test_clean_scores_accepts_empty(self) -> None:
        self.assertEqual(scoring._clean_scores(None, {}), {})
        self.assertEqual(scoring._clean_scores({}, {}), {})
        self.assertEqual(scoring._clean_scores("sans deux-points", {}), {})


class ScoreLineParsingTests(unittest.TestCase):
    """Formes de ligne acceptées dans les blocs de scoring (malus compris)."""

    def test_colon_form(self) -> None:
        self.assertEqual(scoring._clean_scores("vente: -20", {}), {"vente": -20})
        self.assertEqual(scoring._clean_scores("Vente : -20", {}), {"vente": -20})
        self.assertEqual(
            scoring._clean_scores("boulanger: 50\nvente: -20", {}),
            {"boulanger": 50, "vente": -20},
        )

    def test_form_without_colon_is_read(self) -> None:
        # Exemple affiché dans l'explication du scoring : « Contrôle de police
        # -30 ». Sans deux-points, la ligne était ignorée en silence et le bloc
        # se vidait à l'enregistrement.
        self.assertEqual(scoring._clean_scores("vente -20", {}), {"vente": -20})
        self.assertEqual(
            scoring._clean_scores("Contrôle de police -30", {}),
            {"controle de police": -30},
        )

    def test_typographic_minus_is_read(self) -> None:
        # Le moins U+2212 des exemples (« −30 ») et les tirets copiés depuis un
        # traitement de texte valent le signe moins du clavier.
        for line in (
            "vente: \u221220",
            "vente \u221220",
            "vente: \u201320",
            "vente: \u201420",
        ):
            with self.subTest(line=line):
                self.assertEqual(
                    scoring._clean_scores(line, {}), {"vente": -20}
                )

    def test_other_separators_from_a_spreadsheet_are_read(self) -> None:
        self.assertEqual(scoring._clean_scores("vente = -20", {}), {"vente": -20})
        self.assertEqual(scoring._clean_scores("vente\t-20", {}), {"vente": -20})

    def test_decimal_comma_is_accepted(self) -> None:
        self.assertEqual(scoring._clean_scores("vente: -2,5", {}), {"vente": -2})

    def test_keyword_ending_with_a_number_is_not_a_score(self) -> None:
        # « covid 19 » n'est pas « covid » à 19 points : sans deux-points, seul
        # un nombre négatif termine une ligne de barème.
        self.assertEqual(scoring._clean_scores("covid 19", {}), {})

    def test_invalid_lines_are_reported(self) -> None:
        self.assertEqual(scoring.invalid_score_lines("vente: abc"), ["vente: abc"])
        self.assertEqual(scoring.invalid_score_lines("vente -20"), [])
        self.assertEqual(scoring.invalid_score_lines("vente: -20"), [])
        self.assertEqual(scoring.invalid_score_lines("\n  \nvente: -20\n"), [])
        self.assertEqual(scoring.invalid_score_lines(None), [])
        self.assertEqual(scoring.invalid_score_lines({"vente": -20}), [])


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

    def test_whole_expressions_keeps_the_expression_alone(self) -> None:
        # « Expressions complètes uniquement » : « opérateur drone » ne
        # produit ni « opérateur » ni « drone ».
        generated = scoring.generate_from_terms(
            ["Opérateur drone"], whole_title=True, whole_description=True
        )
        title = generated["title_scores"]
        self.assertEqual(
            title, {"operateur drone": scoring.TITLE_TERM_SCORE}
        )
        self.assertEqual(
            generated["description_scores"],
            {"operateur drone": scoring.DESCRIPTION_TERM_SCORE},
        )

    def test_whole_expression_is_chosen_per_field(self) -> None:
        generated = scoring.generate_from_terms(
            ["Opérateur drone"], whole_title=True
        )

        self.assertNotIn("operateur", generated["title_scores"])
        self.assertIn("operateur", generated["description_scores"])

    def test_whole_expressions_keeps_a_single_word_term(self) -> None:
        generated = scoring.generate_from_terms(
            ["Droniste", "Opérateur drone"],
            whole_title=True,
            whole_description=True,
        )
        title = generated["title_scores"]
        self.assertIn("droniste", title)
        self.assertIn("operateur drone", title)
        self.assertNotIn("operateur", title)

    def test_whole_expressions_drops_fragments_from_extra_keywords(self) -> None:
        generated = scoring.generate_from_terms(
            ["Opérateur drone"],
            extra_title=["operateur", "drone", "pilote de drone"],
            whole_title=True,
        )
        title = generated["title_scores"]
        self.assertNotIn("operateur", title)
        self.assertNotIn("drone", title)
        self.assertIn("pilote de drone", title)


class GeneratedBaremeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = (
            scoring.TITLE_SCORES,
            scoring.DESCRIPTION_SCORES,
            scoring.TITLE_PENALTY_SCORES,
            scoring.DESCRIPTION_PENALTY_SCORES,
        )

    def tearDown(self) -> None:
        (
            scoring.TITLE_SCORES,
            scoring.DESCRIPTION_SCORES,
            scoring.TITLE_PENALTY_SCORES,
            scoring.DESCRIPTION_PENALTY_SCORES,
        ) = self._saved

    def _apply(self, terms: list[str]) -> None:
        generated = scoring.generate_from_terms(terms)
        scoring.TITLE_SCORES = generated["title_scores"]
        scoring.DESCRIPTION_SCORES = generated["description_scores"]
        scoring.TITLE_PENALTY_SCORES = {}
        scoring.DESCRIPTION_PENALTY_SCORES = {}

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


class SplitPenaltyTests(unittest.TestCase):
    """Malus séparés : une liste pour le titre, une pour la description."""

    def setUp(self) -> None:
        self._saved = (
            scoring.TITLE_SCORES,
            scoring.DESCRIPTION_SCORES,
            scoring.TITLE_PENALTY_SCORES,
            scoring.DESCRIPTION_PENALTY_SCORES,
        )
        scoring.TITLE_SCORES = {"livreur": 100}
        scoring.DESCRIPTION_SCORES = {}
        scoring.TITLE_PENALTY_SCORES = {"taxi": -30}
        scoring.DESCRIPTION_PENALTY_SCORES = {"vtc": -20}

    def tearDown(self) -> None:
        (
            scoring.TITLE_SCORES,
            scoring.DESCRIPTION_SCORES,
            scoring.TITLE_PENALTY_SCORES,
            scoring.DESCRIPTION_PENALTY_SCORES,
        ) = self._saved

    def _score(self, title: str, description: str) -> tuple[int, str]:
        return scoring.evaluate_score(
            pd.Series({"title": title, "description": description})
        )

    def test_title_penalty_ignores_the_description(self) -> None:
        score, detail = self._score("Livreur", "Permis taxi exigé.")

        self.assertEqual(score, 100)
        self.assertNotIn("malus", detail)

    def test_description_penalty_ignores_the_title(self) -> None:
        score, detail = self._score("Livreur VTC", "Tournées de livraison.")

        self.assertEqual(score, 100)
        self.assertNotIn("malus", detail)

    def test_each_penalty_applies_to_its_own_field(self) -> None:
        score, detail = self._score("Livreur taxi", "Conduite VTC.")

        self.assertEqual(score, 50)
        self.assertIn("malus titre: taxi (-30)", detail)
        self.assertIn("malus description: vtc (-20)", detail)

    def test_same_keyword_in_both_lists_counts_once(self) -> None:
        scoring.TITLE_PENALTY_SCORES = {"taxi": -30}
        scoring.DESCRIPTION_PENALTY_SCORES = {"taxi": -30}

        score, detail = self._score("Livreur taxi", "Ancien taxi.")

        self.assertEqual(score, 70)
        self.assertIn("malus titre: taxi (-30)", detail)
        self.assertNotIn("malus description", detail)


class WholeExpressionsReloadTests(unittest.TestCase):
    """Options « Expressions complètes uniquement » relues avec le barème."""

    def tearDown(self) -> None:
        scoring.reload_settings()

    def _reload(self, whole_expressions: object) -> None:
        settings = {
            "search": {"search_terms": ["Opérateur drone"]},
            "scoring": {
                "title_scores": {
                    "operateur drone": 50,
                    "operateur": 25,
                    "drone": 25,
                    "photographe": 20,
                },
                "description_scores": {"operateur": 10, "lightroom": 10},
                "title_penalty_scores": {"operateur": -30},
                "description_penalty_scores": {},
                "whole_expressions": whole_expressions,
            },
        }
        with mock.patch.object(
            scoring.config, "load_settings", return_value=settings
        ):
            scoring.reload_settings()

    def test_fragments_are_ignored_when_the_option_is_on(self) -> None:
        self._reload({"title_scores": True, "description_scores": True})

        self.assertEqual(
            scoring.TITLE_SCORES, {"operateur drone": 50, "photographe": 20}
        )
        self.assertEqual(scoring.DESCRIPTION_SCORES, {"lightroom": 10})
        # Le malus titre n'est pas coché : sa ligne reste active.
        self.assertEqual(scoring.TITLE_PENALTY_SCORES, {"operateur": -30})

    def test_each_score_field_has_its_own_option(self) -> None:
        self._reload({"title_penalty_scores": True})

        self.assertIn("operateur", scoring.TITLE_SCORES)
        self.assertIn("operateur", scoring.DESCRIPTION_SCORES)
        self.assertEqual(scoring.TITLE_PENALTY_SCORES, {})

    def test_fragments_are_kept_when_the_option_is_off(self) -> None:
        self._reload(False)

        self.assertIn("operateur", scoring.TITLE_SCORES)
        self.assertEqual(scoring.TITLE_PENALTY_SCORES, {"operateur": -30})


class ExpressionMatchingTests(unittest.TestCase):
    """Expressions du barème : entières, articles ignorés, pluriels tolérés."""

    def test_expression_ignores_articles(self) -> None:
        scores = {"pilote de drone": 50}

        for text in ("pilote drone", "pilotes de drones", "pilote du drone"):
            with self.subTest(text=text):
                self.assertEqual(
                    scoring.matched_keywords(text, scores), ["pilote de drone"]
                )
        self.assertEqual(scoring.matched_keywords("pilote video", scores), [])

    def test_single_word_stays_a_substring(self) -> None:
        # Un radical volontaire (« geni » pour « génie ») continue de marcher.
        self.assertEqual(
            scoring.matched_keywords("genie civil", {"geni": -20}), ["geni"]
        )

    def test_expression_suppresses_its_words(self) -> None:
        scores = {"pilote de drone": 50, "pilote": 25, "drone": 25}

        self.assertEqual(
            scoring.matched_keywords("pilote drone", scores),
            ["pilote de drone"],
        )


class LegacyPenaltyMigrationTests(unittest.TestCase):
    """L'ancienne liste unique de malus est reprise dans les deux champs."""

    def test_single_penalty_list_feeds_both_fields(self) -> None:
        settings = scoring.normalize_settings(
            {"title_scores": {"livreur": 50}, "penalty_scores": {"taxi": -30}}
        )

        self.assertEqual(settings["title_penalty_scores"], {"taxi": -30})
        self.assertEqual(settings["description_penalty_scores"], {"taxi": -30})

    def test_split_lists_win_over_the_legacy_list(self) -> None:
        settings = scoring.normalize_settings(
            {
                "penalty_scores": {"taxi": -30},
                "title_penalty_scores": {"vtc": -10},
                "description_penalty_scores": {},
            }
        )

        self.assertEqual(settings["title_penalty_scores"], {"vtc": -10})
        self.assertEqual(settings["description_penalty_scores"], {})


if __name__ == "__main__":
    unittest.main()

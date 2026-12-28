"""Tests du générateur de mots-clés de l'interface (100 % local).

Lancer : python tests/test_webapp_keywords.py
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import filters
import lexicon
import scoring
import webapp


class KeywordTestCase(unittest.TestCase):
    """Isole les données locales (offres du profil) dans un dossier temporaire."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.object(config, "DATA_DIR", Path(self._tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)


class MergeKeywordsTests(KeywordTestCase):
    def test_merge_keywords_deduplicates_and_normalizes(self) -> None:
        merged = webapp.merge_keywords(
            ["Archviz", "3d"], ["archviz", "Blender"], None
        )
        self.assertEqual(merged, ["archviz", "3d", "blender"])


class GenerateKeywordsTests(KeywordTestCase):
    def test_keeps_existing_keywords(self) -> None:
        result = webapp.generate_keywords(["3D Artist"], existing=["Blender"])

        self.assertEqual(result["source"], "local")
        self.assertIn("3d", result["keywords"])
        self.assertIn("blender", result["keywords"])
        self.assertEqual(result["reject_keywords"], [])
        self.assertEqual(result["warnings"], [])

    def test_uses_the_metier_lexicon(self) -> None:
        result = webapp.generate_keywords(["Archviz"])

        keywords = result["keywords"]
        # Les termes saisis d'abord, puis le lexique métier embarqué.
        self.assertEqual(keywords[:1], ["archviz"])
        self.assertIn("artiste 3d", keywords)
        self.assertIn("blender", keywords)
        self.assertEqual(len(keywords), len(set(keywords)))
        self.assertGreater(result["sources"]["lexique"], 0)

    def test_payload_has_no_ai_leftovers(self) -> None:
        result = webapp.generate_keywords(["Archviz"])

        # Plus aucun assistant : pas de modèle, pas de malus, pas de warning.
        self.assertNotIn("model", result)
        self.assertNotIn("penalty_scores", result)
        self.assertEqual(result["source"], "local")
        self.assertEqual(result["warnings"], [])

    def test_without_anything_exploitable_raises(self) -> None:
        with self.assertRaises(ValueError) as raised:
            webapp.generate_keywords(["de la"])
        self.assertIn("aucun mot exploitable", str(raised.exception))


class KeywordGroupTests(KeywordTestCase):
    def test_groups_explain_the_origins(self) -> None:
        result = webapp.generate_keywords(["3D Artist", "Archviz"])

        groups = [group["key"] for group in result["groups"]]
        self.assertEqual(groups[:2], ["titre", "description"])
        for group in result["groups"]:
            self.assertTrue(group["label"])
            self.assertTrue(group["keywords"])

    def test_neighbours_and_corpus_are_opt_in(self) -> None:
        # Métiers proches et vocabulaire des annonces élargissent le filtre :
        # ils sont proposés, jamais retenus d'office.
        with mock.patch.object(
            webapp.corpus_keywords, "suggestions", return_value=["service client"]
        ):
            result = webapp.generate_keywords(["livreur"])

        groups = {group["key"]: group for group in result["groups"]}
        self.assertFalse(groups["voisins"]["selected"])
        self.assertFalse(groups["offres"]["selected"])
        self.assertEqual(groups["offres"]["keywords"], ["service client"])
        self.assertNotIn("service client", result["keywords"])
        self.assertNotIn("magasinier", result["keywords"])
        self.assertEqual(result["sources"]["offres"], 1)
        self.assertGreater(result["sources"]["voisins"], 0)


class SplitKeywordListsTests(KeywordTestCase):
    """Le générateur remplit séparément les listes titre et description."""

    def test_groups_carry_their_target_field(self) -> None:
        result = webapp.generate_keywords(["Archviz"])

        fields = {group["key"]: group["field"] for group in result["groups"]}
        self.assertEqual(fields["titre"], "title")
        self.assertEqual(fields["description"], "description")
        self.assertEqual(fields.get("voisins", "title"), "title")
        self.assertEqual(fields.get("offres", "description"), "description")

    def test_title_and_description_keywords_are_split(self) -> None:
        result = webapp.generate_keywords(["Archviz"])

        title = result["title_keywords"]
        description = result["description_keywords"]
        self.assertTrue(title)
        self.assertTrue(description)
        self.assertEqual(
            set(result["keywords"]), set(title) | set(description)
        )
        groups = {group["key"]: group for group in result["groups"]}
        self.assertIn(groups["titre"]["keywords"][0], title)
        self.assertIn(groups["description"]["keywords"][0], description)

    def test_existing_keywords_are_kept_in_their_list(self) -> None:
        result = webapp.generate_keywords(
            ["Archviz"],
            existing=["indesign"],
            existing_description=["permis b"],
        )

        self.assertIn("indesign", result["title_keywords"])
        self.assertIn("permis b", result["description_keywords"])
        self.assertNotIn("permis b", result["title_keywords"])


class ScoringGeneratorTests(KeywordTestCase):
    def test_scoring_generator_never_produces_penalty_scores(self) -> None:
        generated = scoring.generate_from_terms(["3D Artist", "Archviz"])

        self.assertTrue(generated["title_scores"])
        self.assertEqual(
            set(generated), {"title_scores", "description_scores"}
        )


class WholeExpressionTests(KeywordTestCase):
    """Options « Expressions complètes uniquement » du générateur."""

    def test_expression_is_not_split_into_words(self) -> None:
        result = webapp.generate_keywords(
            ["Opérateur drone"], whole_title=True, whole_description=True
        )

        self.assertIn("operateur drone", result["title_keywords"])
        self.assertIn("operateur drone", result["description_keywords"])
        for keywords in (result["title_keywords"], result["description_keywords"]):
            self.assertNotIn("operateur", keywords)
            self.assertNotIn("drone", keywords)

    def test_expression_is_chosen_per_field(self) -> None:
        result = webapp.generate_keywords(["Opérateur drone"], whole_title=True)

        self.assertIn("operateur drone", result["title_keywords"])
        self.assertNotIn("operateur", result["title_keywords"])
        self.assertIn("operateur", result["description_keywords"])

    def test_words_are_still_added_by_default(self) -> None:
        result = webapp.generate_keywords(["Opérateur drone"])

        self.assertIn("operateur", result["title_keywords"])
        self.assertIn("drone", result["title_keywords"])

    def test_fragment_of_a_search_term_is_removed_from_existing(self) -> None:
        result = webapp.generate_keywords(
            ["Opérateur drone"],
            existing=["operateur", "drone", "lightroom"],
            whole_title=True,
        )

        self.assertNotIn("operateur", result["title_keywords"])
        self.assertNotIn("drone", result["title_keywords"])
        self.assertIn("lightroom", result["title_keywords"])

    def test_description_list_keeps_its_words_when_its_option_is_off(self) -> None:
        result = webapp.generate_keywords(
            ["Opérateur drone"],
            existing_description=["operateur"],
            whole_title=True,
            whole_description=False,
        )

        self.assertIn("operateur", result["description_keywords"])

    def test_single_word_search_term_keeps_its_keywords(self) -> None:
        # « droniste » n'est pas un morceau de « drone » : ses mots-clés
        # restent intacts.
        result = webapp.generate_keywords(
            ["Droniste"],
            existing=["droniste"],
            whole_title=True,
            whole_description=True,
        )

        self.assertIn("droniste", result["title_keywords"])

    def test_gender_variant_stays_a_full_expression(self) -> None:
        suggestions = lexicon.suggestions(["Opérateur drone"], whole_expressions=True)

        self.assertIn("operatrice drone", suggestions["titre"])
        self.assertNotIn("operatrice", suggestions["titre"])


class WholeExpressionRequestTests(unittest.TestCase):
    """Options demandées par la page, sinon réglage enregistré du profil."""

    def test_page_options_win(self) -> None:
        with mock.patch.object(
            config,
            "load_settings",
            return_value={
                "filters": {
                    "whole_expressions": {"title_keywords": False}
                }
            },
        ):
            options = webapp._payload_whole_expressions(
                {"whole_expressions": {"title_keywords": True}},
                filters.normalize_whole_expressions,
                "filters",
            )

        self.assertTrue(options["title_keywords"])
        self.assertFalse(options["description_keywords"])

    def test_saved_setting_is_the_fallback(self) -> None:
        with mock.patch.object(
            config,
            "load_settings",
            return_value={
                "scoring": {"whole_expressions": {"title_scores": True}}
            },
        ):
            options = webapp._payload_whole_expressions(
                {}, scoring.normalize_whole_expressions, "scoring"
            )

        self.assertTrue(options["title_scores"])
        self.assertFalse(options["description_scores"])

    def test_without_any_setting_everything_is_off(self) -> None:
        with mock.patch.object(config, "load_settings", return_value={}):
            options = webapp._payload_whole_expressions(
                {}, filters.normalize_whole_expressions, "filters"
            )

        self.assertFalse(any(options.values()))


class PageWiringTests(unittest.TestCase):
    """La page des réglages doit exposer les propositions cliquables."""

    def test_settings_page_exposes_the_suggestion_panel(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(
            encoding="utf-8"
        )

        self.assertIn('id="keyword-suggestions"', html)
        for checkbox in (
            "whole-title-keywords",
            "whole-description-keywords",
            "whole-reject-keywords",
            "whole-description-reject-keywords",
            "whole-title-scores",
            "whole-description-scores",
            "whole-title-penalty-scores",
            "whole-description-penalty-scores",
        ):
            self.assertIn(f'id="{checkbox}"', html, checkbox)

    def test_app_js_renders_clickable_suggestions(self) -> None:
        script = (config.BASE_DIR / "web" / "app.js").read_text(encoding="utf-8")

        self.assertIn("renderKeywordSuggestions", script)
        self.assertIn("toggleKeywordLine", script)
        self.assertIn("keywordGroupsState", script)
        self.assertIn("whole-title-keywords", script)


if __name__ == "__main__":
    unittest.main()

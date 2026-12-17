"""Tests du lexique métier embarqué (option B : zéro configuration)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import lexicon
from dedup import normalize_text


class BundledLexiconTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.profile = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_bundled_lexicon_covers_many_families(self) -> None:
        familles = lexicon.load_families(self.profile)
        self.assertGreaterEqual(len(familles), 40)
        for key, family in familles.items():
            self.assertTrue(family["termes"], key)
            self.assertTrue(family["titre"], key)
            self.assertTrue(family["description"], key)

    def test_entries_are_normalized(self) -> None:
        familles = lexicon.load_families(self.profile)
        for family in familles.values():
            for name in ("termes", "titre", "description", "voisins"):
                for keyword in family[name]:
                    self.assertEqual(keyword, normalize_text(keyword))
                    self.assertEqual(keyword, " ".join(keyword.split()))


class MatchingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.profile = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_search_terms_trigger_their_family(self) -> None:
        familles = lexicon.matched_families(
            ["livreur", "chauffeur", "coursier", "conducteur"], self.profile
        )
        self.assertEqual(familles, ["transport_livraison"])

    def test_longest_trigger_wins(self) -> None:
        # « conducteur » seul renvoie au transport ; « conducteur de travaux »
        # est plus précis et écarte la famille transport.
        self.assertEqual(
            lexicon.matched_families(["conducteur de travaux"], self.profile),
            ["conducteur_travaux"],
        )

    def test_feminine_form_triggers_the_masculine_family(self) -> None:
        self.assertEqual(
            lexicon.matched_families(["chauffeuse"], self.profile),
            ["transport_livraison"],
        )

    def test_no_family_for_empty_or_generic_terms(self) -> None:
        self.assertEqual(lexicon.matched_families(["", "  "], self.profile), [])
        self.assertEqual(lexicon.matched_families(["de la"], self.profile), [])
        self.assertEqual(
            lexicon.suggestions(["de la"], self.profile),
            {"titre": [], "description": [], "voisins": [], "familles": []},
        )

    def test_routier_trigger_selects_the_truck_family(self) -> None:
        # « chauffeur routier » est plus précis que « chauffeur » : la famille
        # livraison (véhicules légers) ne se déclenche pas.
        self.assertEqual(
            lexicon.matched_families(["chauffeur routier"], self.profile),
            ["transport_routier"],
        )
        self.assertEqual(
            lexicon.matched_families(["chauffeur poids lourd"], self.profile),
            ["transport_routier"],
        )


class VariantTests(unittest.TestCase):
    def test_feminine_variants(self) -> None:
        self.assertIn("chauffeuse", lexicon.variants("chauffeur"))
        self.assertIn("conductrice", lexicon.variants("conducteur"))
        self.assertIn("technicienne", lexicon.variants("technicien"))
        self.assertIn("assistante", lexicon.variants("assistant"))

    def test_masculine_from_feminine(self) -> None:
        self.assertIn("chauffeur", lexicon.variants("chauffeuse"))
        self.assertIn("conducteur", lexicon.variants("conductrice"))

    def test_short_words_have_no_variant(self) -> None:
        self.assertEqual(lexicon.variants("chef"), [])
        self.assertEqual(lexicon.variants("3d"), [])


class SuggestionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.profile = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_transport_profile_gets_titles_and_tools(self) -> None:
        result = lexicon.suggestions(["livreur", "chauffeur"], self.profile)
        self.assertEqual(result["familles"], ["transport_livraison"])
        self.assertIn("chauffeur livreur", result["titre"])
        self.assertIn("permis b", result["description"])
        # Inutile de reproposer un terme déjà saisi.
        self.assertNotIn("livreur", result["titre"])
        self.assertNotIn("chauffeur", result["titre"])

    def test_three_d_profile_gets_tools(self) -> None:
        result = lexicon.suggestions(["Archviz", "3D Artist"], self.profile)
        self.assertIn("3ds max", result["description"])
        self.assertIn("vray", result["description"])
        self.assertNotIn("3d artist", result["titre"])

    def test_suggestions_are_capped(self) -> None:
        result = lexicon.suggestions(["livreur", "chauffeur"], self.profile)
        self.assertLessEqual(len(result["titre"]), lexicon.MAX_TITLE_KEYWORDS)
        self.assertLessEqual(
            len(result["description"]), lexicon.MAX_DESCRIPTION_KEYWORDS
        )

    def test_only_allowed_keywords_are_produced(self) -> None:
        result = lexicon.suggestions(["livreur"], self.profile)
        self.assertEqual(
            set(result), {"titre", "description", "voisins", "familles"}
        )

    def test_delivery_profile_gets_no_truck_keywords(self) -> None:
        # Un livreur de pizza n'a que faire du permis CE ni des CACES : la
        # famille routière reste séparée.
        result = lexicon.suggestions(
            ["livreur", "chauffeur", "coursier", "conducteur"], self.profile
        )
        self.assertEqual(result["familles"], ["transport_livraison"])
        self.assertIn("permis b", result["description"])
        self.assertIn("scooter", result["description"])
        for truck_only in ("permis ce", "fimo", "adr", "caces 5"):
            self.assertNotIn(truck_only, result["description"])
            self.assertNotIn(truck_only, result["titre"])

    def test_neighbours_are_proposed_separately(self) -> None:
        # Les métiers proches élargissent le filtre : ils ne sont jamais
        # mélangés aux intitulés retenus par défaut.
        result = lexicon.suggestions(["livreur"], self.profile)
        self.assertIn("magasinier", result["voisins"])
        self.assertNotIn("magasinier", result["titre"])
        self.assertLessEqual(len(result["voisins"]), lexicon.MAX_NEIGHBOUR_KEYWORDS)

    def test_personal_lexicon_is_merged(self) -> None:
        (self.profile / lexicon.PERSONAL_LEXICON_NAME).write_text(
            json.dumps(
                {
                    "familles": {
                        "fromagerie": {
                            "termes": ["fromager"],
                            "titre": ["fromager affineur"],
                            "description": ["affinage"],
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        result = lexicon.suggestions(["fromager"], self.profile)
        self.assertEqual(result["familles"], ["fromagerie"])
        self.assertIn("fromager affineur", result["titre"])
        self.assertIn("affinage", result["description"])

    def test_broken_personal_lexicon_is_ignored(self) -> None:
        (self.profile / lexicon.PERSONAL_LEXICON_NAME).write_text(
            "{ pas du json", encoding="utf-8"
        )
        familles = lexicon.load_families(self.profile)
        self.assertGreaterEqual(len(familles), 40)

    def test_missing_bundled_lexicon_returns_nothing(self) -> None:
        original = lexicon.LEXICON_PATH
        lexicon.LEXICON_PATH = self.profile / "absent.json"
        try:
            self.assertEqual(lexicon.load_families(self.profile), {})
            self.assertEqual(
                lexicon.suggestions(["livreur"], self.profile),
                {"titre": [], "description": [], "voisins": [], "familles": []},
            )
        finally:
            lexicon.LEXICON_PATH = original


class FamilyIsolationTests(unittest.TestCase):
    """Un univers ne doit pas déclencher les mots-clés d'un autre."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.profile = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_video_game_terms_do_not_trigger_archviz(self) -> None:
        terms = [
            "Level Designer",
            "Level Design",
            "Environment Artist",
            "Environment Designer",
            "Game Artist",
            "World Builder",
            "3D Artist jeu vidéo",
            "Game Environment",
        ]
        familles = lexicon.matched_families(terms, self.profile)
        self.assertIn("jeu_video", familles)
        # « 3d » et « videos » déclenchaient archviz et audiovisuel.
        self.assertNotIn("archviz_3d", familles)
        self.assertNotIn("audiovisuel_video", familles)
        suggestions = lexicon.suggestions(terms, self.profile)
        keywords = suggestions["titre"] + suggestions["description"]
        for forbidden in (
            "archviz",
            "architecte 3d",
            "modeleur 3d",
            "3ds max",
            "vray",
            "twinmotion",
            "lumion",
        ):
            self.assertNotIn(forbidden, keywords)
        self.assertIn("character artist", suggestions["titre"])
        self.assertIn("zbrush", suggestions["description"])

    def test_archviz_terms_still_trigger_archviz(self) -> None:
        familles = lexicon.matched_families(
            ["Archviz", "Architecte 3D", "3ds Max Archviz"], self.profile
        )
        self.assertIn("archviz_3d", familles)
        suggestions = lexicon.suggestions(["Archviz"], self.profile)
        self.assertIn("architecte 3d", suggestions["titre"])
        self.assertIn("vray", suggestions["description"])

    def test_ui_artist_does_not_trigger_web_design(self) -> None:
        # « UI Artist » (jeu vidéo) ne doit plus déclencher la famille web/UX.
        familles = lexicon.matched_families(["UI Artist"], self.profile)
        self.assertNotIn("web_design_ui", familles)

    def test_video_game_term_does_not_trigger_audiovisual(self) -> None:
        familles = lexicon.matched_families(["3D Artist jeu vidéo"], self.profile)
        self.assertNotIn("audiovisuel_video", familles)


if __name__ == "__main__":
    unittest.main()

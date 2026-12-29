"""Tests unitaires du matching des mots-clés métier et des critères d'offre.

Lancer : python tests/test_filters.py
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

import filters
from dedup import normalize_text


def make_row(**overrides: object) -> pd.Series:
    """Ligne d'offre minimale pour les tests de détection."""
    base: dict[str, object] = {
        "title": "",
        "description": "",
        "company": "",
        "job_type": "",
        "work_from_home_type": "",
        "is_remote": None,
    }
    base.update(overrides)
    return pd.Series(base)


class KeywordMatchingTests(unittest.TestCase):
    def test_whole_word_3d(self) -> None:
        self.assertEqual(
            filters.find_keywords_word(
                "architecte solution plm 3dexperience", ["3d"]
            ),
            [],
        )
        self.assertEqual(
            filters.find_keywords_word("infographiste 3d", ["3d"]), ["3d"]
        )
        self.assertEqual(
            filters.find_keywords_word("3d artist", ["3d", "3d artist"]),
            ["3d", "3d artist"],
        )
        self.assertEqual(
            filters.find_keywords_word("3ds max", ["3d"]), ["3d"]
        )

    def test_plural_variants(self) -> None:
        self.assertEqual(
            filters.find_keywords_word(
                "environment artists", ["environment artist"]
            ),
            ["environment artist"],
        )
        self.assertEqual(filters.find_keywords_word("games", ["game"]), ["game"])
        self.assertEqual(
            filters.find_keywords_word("characters", ["character"]), ["character"]
        )

    def test_whole_word_avoids_partial_tool_names(self) -> None:
        self.assertEqual(
            filters.find_keywords_word("international internship", ["intern"]),
            [],
        )
        self.assertEqual(
            filters.find_keywords_word("intern program", ["intern"]),
            ["intern"],
        )

    def test_expression_requires_every_word(self) -> None:
        # Une expression complète n'est jamais reconnue par un seul de ses
        # mots : « operateur » seul ne vaut pas « operateur drone ».
        self.assertEqual(
            filters.find_keywords_word("operateur de saisie", ["operateur drone"]),
            [],
        )
        self.assertEqual(
            filters.find_keywords_word("drone photographe", ["operateur drone"]),
            [],
        )
        self.assertEqual(
            filters.find_keywords_word("operateur drone", ["operateur drone"]),
            ["operateur drone"],
        )

    def test_expression_accepts_a_plural_on_each_word(self) -> None:
        self.assertEqual(
            filters.find_keywords_word("operateurs drones", ["operateur drone"]),
            ["operateur drone"],
        )
        self.assertEqual(
            filters.find_keywords_word(
                "prise de vues aeriennes", ["prise de vue aerienne"]
            ),
            ["prise de vue aerienne"],
        )
        self.assertEqual(
            filters.find_keywords_word("operateur video", ["operateur drone"]),
            [],
        )

    def test_expression_ignores_articles(self) -> None:
        # Articles définis, partitifs et contractés : « pilote de drone »
        # vaut « pilote drone ».
        for text in (
            "pilote drone",
            "pilote de drone",
            "pilote du drone",
            "pilotes de drones",
            "pilote des drones",
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    filters.find_keywords_word(text, ["pilote de drone"]),
                    ["pilote de drone"],
                )
        self.assertEqual(
            filters.find_keywords_word("pilote drone", ["pilote de drone"]),
            ["pilote de drone"],
        )
        self.assertEqual(
            filters.find_keywords_word("pilote video drone", ["pilote de drone"]),
            [],
        )

    def test_ligatures_match_plain_letters(self) -> None:
        # « cœur » et « coeur » donnent le même texte normalisé.
        self.assertEqual(
            filters.find_keywords_word(
                normalize_text("Cœur de métier"), ["coeur de metier"]
            ),
            ["coeur de metier"],
        )


class ContractDetectionTests(unittest.TestCase):
    def test_contract_from_title(self) -> None:
        cases = {
            "Développeur CDI (H/F)": {"cdi"},
            "Chargé de mission CDD": {"cdd"},
            "Stage - Assistant marketing": {"stage"},
            "Alternance développeur web": {"alternance"},
            "Intérim - Agent logistique": {"interim"},
            "Mission freelance": {"freelance"},
        }
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(
                    filters.contract_types_of(make_row(title=title)), expected
                )

    def test_contract_word_boundaries(self) -> None:
        self.assertEqual(
            filters.contract_types_of(make_row(title="Coordinateur international")),
            set(),
        )

    def test_contract_from_job_type(self) -> None:
        cases = {
            "fulltime": {"cdi"},
            "contract": {"cdd"},
            "temporary": {"interim"},
            "internship": {"stage"},
        }
        for job_type, expected in cases.items():
            with self.subTest(job_type=job_type):
                row = make_row(title="Graphiste", job_type=job_type)
                self.assertEqual(filters.contract_types_of(row), expected)
        self.assertEqual(
            filters.contract_types_of(
                make_row(title="Graphiste", job_type="parttime")
            ),
            set(),
        )

    def test_fulltime_alone_does_not_hide_a_platform_contract(self) -> None:
        """« temporary, fulltime » (HelloWork) est un intérim, pas un CDI."""
        cases = {
            "temporary, fulltime": {"interim"},
            "internship, fulltime": {"stage"},
            "contract, fulltime": {"cdd"},
            "fulltime, parttime": {"cdi"},
        }
        for job_type, expected in cases.items():
            with self.subTest(job_type=job_type):
                row = make_row(title="Animateur commercial", job_type=job_type)
                self.assertEqual(filters.contract_types_of(row), expected)

    def test_interim_contract_is_rejected_even_with_fulltime(self) -> None:
        saved = filters.ALLOWED_CONTRACT_TYPES
        filters.ALLOWED_CONTRACT_TYPES = ["cdi", "cdd", "freelance"]
        try:
            keep, reason = filters.evaluate_job(
                make_row(
                    title="Animateur Commercial Jeux Vidéos H/F",
                    job_type="temporary, fulltime",
                )
            )
        finally:
            filters.ALLOWED_CONTRACT_TYPES = saved
        self.assertFalse(keep)
        self.assertIn("contrat exclu : interim", reason)

    def test_contract_from_description(self) -> None:
        row = make_row(
            title="Graphiste",
            description="Contrat à durée déterminée de 6 mois renouvelable.",
        )
        self.assertEqual(filters.contract_types_of(row), {"cdd"})


class DurationDetectionTests(unittest.TestCase):
    def test_duration(self) -> None:
        self.assertEqual(
            filters.work_duration_of(
                make_row(description="Poste à temps partiel (20h/semaine).")
            ),
            "parttime",
        )
        self.assertEqual(
            filters.work_duration_of(make_row(title="Graphiste à temps plein")),
            "fulltime",
        )
        self.assertEqual(
            filters.work_duration_of(make_row(job_type="parttime")), "parttime"
        )
        self.assertEqual(
            filters.work_duration_of(make_row(job_type="fulltime")), "fulltime"
        )
        self.assertEqual(filters.work_duration_of(make_row(title="Graphiste")), "")


class RemoteDetectionTests(unittest.TestCase):
    def test_remote_from_platform_field(self) -> None:
        self.assertEqual(
            filters.remote_mode_of(make_row(work_from_home_type="Hybrid")), "partial"
        )
        self.assertEqual(
            filters.remote_mode_of(make_row(work_from_home_type="Remote")), "full"
        )

    def test_remote_from_text(self) -> None:
        cases = {
            "100% télétravail": "full",
            "Télétravail complet possible": "full",
            "Poste intégralement en télétravail": "full",
            "Entièrement en télétravail (8 semaines)": "full",
            "2 jours de télétravail par semaine": "partial",
            "Poste en hybride": "partial",
            "Pas de télétravail": "none",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(
                    filters.remote_mode_of(make_row(description=text)), expected
                )

    def test_remote_from_flag(self) -> None:
        self.assertEqual(filters.remote_mode_of(make_row(is_remote=True)), "full")
        self.assertEqual(filters.remote_mode_of(make_row(is_remote=False)), "none")
        self.assertEqual(filters.remote_mode_of(make_row(title="Graphiste")), "")


class CriteriaFilteringTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = {
            name: getattr(filters, name)
            for name in (
                "TITLE_KEYWORDS",
                "DESCRIPTION_KEYWORDS",
                "TITLE_REJECT_KEYWORDS",
                "DESCRIPTION_REJECT_KEYWORDS",
                "ALLOWED_CONTRACT_TYPES",
                "ALLOWED_WORK_DURATIONS",
                "ALLOWED_REMOTE_MODES",
            )
        }

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(filters, name, value)

    def _configure(self, **overrides: object) -> None:
        for name, value in overrides.items():
            setattr(filters, name, value)

    def test_excluded_contract_is_rejected(self) -> None:
        self._configure(
            TITLE_KEYWORDS=["graphiste"],
            DESCRIPTION_KEYWORDS=[],
            TITLE_REJECT_KEYWORDS=[],
            DESCRIPTION_REJECT_KEYWORDS=[],
            ALLOWED_CONTRACT_TYPES=["cdi"],
            ALLOWED_WORK_DURATIONS=[],
            ALLOWED_REMOTE_MODES=[],
        )
        keep, reason = filters.evaluate_job(make_row(title="Graphiste en stage"))
        self.assertFalse(keep)
        self.assertIn("contrat exclu", reason)
        keep, _ = filters.evaluate_job(make_row(title="Graphiste CDI"))
        self.assertTrue(keep)

    def test_unknown_criteria_are_kept(self) -> None:
        self._configure(
            TITLE_KEYWORDS=["graphiste"],
            DESCRIPTION_KEYWORDS=[],
            TITLE_REJECT_KEYWORDS=[],
            DESCRIPTION_REJECT_KEYWORDS=[],
            ALLOWED_CONTRACT_TYPES=["cdi"],
            ALLOWED_WORK_DURATIONS=["fulltime"],
            ALLOWED_REMOTE_MODES=["none"],
        )
        keep, _ = filters.evaluate_job(make_row(title="Graphiste"))
        self.assertTrue(keep)

    def test_stage_alternance_label_keeps_both_contracts(self) -> None:
        """« Stage / Alternance » (LinkedIn) couvre les deux contrats."""
        self._configure(
            TITLE_KEYWORDS=["character artist"],
            DESCRIPTION_KEYWORDS=[],
            TITLE_REJECT_KEYWORDS=[],
            DESCRIPTION_REJECT_KEYWORDS=[],
            ALLOWED_CONTRACT_TYPES=["cdi", "cdd", "freelance"],
            ALLOWED_WORK_DURATIONS=[],
            ALLOWED_REMOTE_MODES=[],
        )
        row = make_row(
            title="3D Character Artist", job_type="internship, alternance"
        )
        self.assertEqual(filters.contract_types_of(row), {"stage", "alternance"})
        keep, reason = filters.evaluate_job(row)
        self.assertFalse(keep)
        self.assertIn("contrat exclu", reason)

        # Si l'alternance est acceptée, l'offre revient : le libellé reste
        # fidèle au critère LinkedIn au lieu d'être réduit au stage.
        filters.ALLOWED_CONTRACT_TYPES = ["alternance"]
        keep, _ = filters.evaluate_job(row)
        self.assertTrue(keep)

    def test_duration_and_remote_filters(self) -> None:
        self._configure(
            TITLE_KEYWORDS=["graphiste"],
            DESCRIPTION_KEYWORDS=[],
            TITLE_REJECT_KEYWORDS=[],
            DESCRIPTION_REJECT_KEYWORDS=[],
            ALLOWED_CONTRACT_TYPES=[],
            ALLOWED_WORK_DURATIONS=["fulltime"],
            ALLOWED_REMOTE_MODES=["full"],
        )
        keep, reason = filters.evaluate_job(
            make_row(title="Graphiste", description="Temps partiel, 100% télétravail")
        )
        self.assertFalse(keep)
        self.assertIn("durée exclue", reason)
        keep, reason = filters.evaluate_job(
            make_row(title="Graphiste", description="Pas de télétravail")
        )
        self.assertFalse(keep)
        self.assertIn("télétravail exclu", reason)
        keep, _ = filters.evaluate_job(
            make_row(title="Graphiste", description="100% télétravail")
        )
        self.assertTrue(keep)

    def test_without_business_keywords_everything_passes(self) -> None:
        self._configure(
            TITLE_KEYWORDS=[],
            DESCRIPTION_KEYWORDS=[],
            TITLE_REJECT_KEYWORDS=[],
            DESCRIPTION_REJECT_KEYWORDS=[],
            ALLOWED_CONTRACT_TYPES=[],
            ALLOWED_WORK_DURATIONS=[],
            ALLOWED_REMOTE_MODES=[],
        )
        keep, reason = filters.evaluate_job(make_row(title="Plombier chauffagiste"))
        self.assertTrue(keep)
        self.assertIn("filtre désactivé", reason)


class SearchTermsAsKeywordsTests(unittest.TestCase):
    def tearDown(self) -> None:
        filters.reload_settings()

    def _reload(self, filter_block: dict, search_terms: list[str]) -> None:
        settings = {
            "search": {"search_terms": search_terms},
            "filters": filter_block,
        }
        with mock.patch.object(filters.config, "load_settings", return_value=settings):
            filters.reload_settings()

    def test_search_terms_are_added_by_default(self) -> None:
        self._reload(
            {"title_keywords": ["graphiste"], "description_keywords": []},
            ["Archviz", "3D Artist"],
        )

        self.assertIn("graphiste", filters.TITLE_KEYWORDS)
        self.assertIn("archviz", filters.TITLE_KEYWORDS)
        self.assertIn("3d artist", filters.TITLE_KEYWORDS)
        self.assertIn("archviz", filters.DESCRIPTION_KEYWORDS)

    def test_search_terms_cannot_be_disabled(self) -> None:
        self._reload(
            {
                "title_keywords": ["graphiste"],
                "filter_with_search_terms": False,
            },
            ["Archviz"],
        )

        self.assertIn("graphiste", filters.TITLE_KEYWORDS)
        self.assertIn("archviz", filters.TITLE_KEYWORDS)
        self.assertIn("archviz", filters.DESCRIPTION_KEYWORDS)

    def test_empty_authorized_keywords_use_search_terms(self) -> None:
        self._reload({"title_keywords": []}, ["Archviz"])

        self.assertEqual(filters.TITLE_KEYWORDS, ["archviz"])
        self.assertEqual(filters.DESCRIPTION_KEYWORDS, ["archviz"])

    def test_whole_expressions_ignores_fragments_of_search_terms(self) -> None:
        # « Expressions complètes uniquement » dans le titre : « operateur »
        # n'est qu'un morceau du terme « Opérateur drone » et ne vaut pas seul.
        self._reload(
            {
                "title_keywords": ["operateur", "lightroom"],
                "description_keywords": ["drone", "photoshop"],
                "whole_expressions": {"title_keywords": True},
            },
            ["Opérateur drone"],
        )

        self.assertNotIn("operateur", filters.TITLE_KEYWORDS)
        self.assertIn("operateur drone", filters.TITLE_KEYWORDS)
        self.assertIn("lightroom", filters.TITLE_KEYWORDS)
        # La description n'est pas cochée : ses mots-clés restent intacts.
        self.assertIn("drone", filters.DESCRIPTION_KEYWORDS)
        self.assertIn("photoshop", filters.DESCRIPTION_KEYWORDS)

    def test_whole_expressions_reject_list_has_its_own_option(self) -> None:
        self._reload(
            {
                "title_keywords": [],
                "reject_keywords": ["inspection", "guerre"],
                "description_reject_keywords": ["inspection"],
                "whole_expressions": {
                    "title_keywords": True,
                    "reject_keywords": True,
                },
            },
            ["Inspection drone"],
        )

        self.assertEqual(filters.TITLE_REJECT_KEYWORDS, ["guerre"])
        self.assertEqual(filters.DESCRIPTION_REJECT_KEYWORDS, ["inspection"])

    def test_whole_expressions_accepts_a_single_boolean(self) -> None:
        self._reload(
            {
                "title_keywords": ["operateur"],
                "description_keywords": ["drone"],
                "whole_expressions": True,
            },
            ["Opérateur drone"],
        )

        self.assertNotIn("operateur", filters.TITLE_KEYWORDS)
        self.assertNotIn("drone", filters.DESCRIPTION_KEYWORDS)

    def test_fragments_are_kept_when_the_option_is_off(self) -> None:
        self._reload(
            {"title_keywords": ["operateur"]}, ["Opérateur drone"]
        )

        self.assertIn("operateur", filters.TITLE_KEYWORDS)


class SeparateKeywordListsTests(unittest.TestCase):
    """Mots-clés autorisés et interdits : une liste par champ (titre / description)."""

    def tearDown(self) -> None:
        filters.reload_settings()

    def _reload(self, filter_block: dict) -> None:
        settings = {"search": {"search_terms": []}, "filters": filter_block}
        with mock.patch.object(
            filters.config, "load_settings", return_value=settings
        ):
            filters.reload_settings()

    def test_title_and_description_lists_are_kept_separate(self) -> None:
        self._reload(
            {
                "title_keywords": ["graphiste"],
                "description_keywords": ["Photoshop", "InDesign"],
                "reject_keywords": ["Stage"],
                "description_reject_keywords": ["Bénévolat"],
            }
        )

        self.assertEqual(filters.TITLE_KEYWORDS, ["graphiste"])
        self.assertEqual(filters.DESCRIPTION_KEYWORDS, ["photoshop", "indesign"])
        self.assertEqual(filters.TITLE_REJECT_KEYWORDS, ["stage"])
        self.assertEqual(filters.DESCRIPTION_REJECT_KEYWORDS, ["benevolat"])

    def test_reject_lists_each_check_their_own_field(self) -> None:
        self._reload(
            {
                "title_keywords": ["graphiste"],
                "description_keywords": [],
                "reject_keywords": ["stage"],
                "description_reject_keywords": ["benevolat"],
            }
        )

        # Un mot de la liste description ne rejette pas une offre dont le titre
        # est reconnu (et inversement).
        keep, reason = filters.evaluate_job(
            make_row(
                title="Graphiste",
                description="Mission bénévole en association.",
            )
        )
        self.assertTrue(keep, reason)

        keep, reason = filters.evaluate_job(
            make_row(title="Graphiste", description="Bénévolat et graphisme.")
        )
        self.assertFalse(keep)
        self.assertIn("description hors sujet", reason)


if __name__ == "__main__":
    unittest.main()

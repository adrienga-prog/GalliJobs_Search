"""Tests de l'apprentissage des mots-clés sur les offres déjà collectées."""

from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import corpus_keywords

COLUMNS: tuple[str, ...] = ("id", "title", "company", "location", "description", "search_term")


def write_corpus(
    folder: Path, rows: list[dict[str, str]], name: str = "jobs_deduped.csv"
) -> Path:
    """Écrit un CSV d'offres minimal, au format du programme."""
    path = folder / name
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for index, row in enumerate(rows):
            writer.writerow({"id": str(index), **row})
    return path


def offer(
    title: str,
    description: str = "",
    company: str = "Groupe Transports Dupont",
    location: str = "Lyon, France",
) -> dict[str, str]:
    return {
        "title": title,
        "description": description,
        "company": company,
        "location": location,
        "search_term": "livreur",
    }


class CorpusTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.profile = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _transport_corpus(self) -> None:
        rows = [
            offer(
                "Chauffeur Poids Lourd H/F",
                "Permis CE exigé. Longue distance.",
                company="Groupe Transports Dupont",
            ),
            offer(
                "Chauffeur Poids Lourd H/F",
                "Permis CE exigé. Livraison regionale.",
                company="Sanders",
            ),
            offer(
                "Chauffeur Poids Lourd H/F",
                "Permis CE exigé. Tournees de nuit.",
                company="Supplay",
            ),
            offer(
                "Chauffeur Messagerie H/F",
                "Manutention legere et livraison.",
                company="Groupe Transports Dupont",
            ),
            offer(
                "Chauffeur Messagerie H/F",
                "Manutention legere, tournees.",
                company="Sanders",
            ),
            offer(
                "Coiffeur H/F",
                "Coupe, coloration, accueil en salon.",
                company="Salon Belle",
            ),
            offer(
                "Coiffeur H/F",
                "Coupe et soins.",
                company="Salon Belle",
            ),
        ]
        write_corpus(self.profile, rows)

    def test_learns_recurring_title_keywords(self) -> None:
        self._transport_corpus()
        keywords = corpus_keywords.suggestions(["livreur", "chauffeur"], self.profile)
        self.assertTrue(
            any("poids lourd" in keyword for keyword in keywords), keywords
        )
        self.assertTrue(any("messagerie" in keyword for keyword in keywords), keywords)

    def test_companies_and_cities_are_never_keywords(self) -> None:
        self._transport_corpus()
        keywords = corpus_keywords.suggestions(["livreur", "chauffeur"], self.profile)
        joined = " ".join(keywords)
        self.assertNotIn("dupont", joined)
        self.assertNotIn("lyon", joined)

    def test_offers_about_another_job_are_ignored(self) -> None:
        self._transport_corpus()
        self.assertEqual(
            corpus_keywords.suggestions(["coiffeur"], self.profile),
            [],
        )

    def test_without_corpus_returns_empty(self) -> None:
        self.assertEqual(corpus_keywords.suggestions(["livreur"], self.profile), [])

    def test_stopword_terms_learn_nothing(self) -> None:
        # « de la » figure dans presque toutes les annonces : aucun mot-clé.
        self._transport_corpus()
        self.assertEqual(corpus_keywords.suggestions(["de la"], self.profile), [])
        self.assertEqual(corpus_keywords.suggestions(["H/F", "CDI"], self.profile), [])


class CorpusFilterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.profile = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _mixed_corpus(self) -> None:
        rows = [
            offer(
                "Chauffeur Poids Lourd H/F",
                "Permis CE. Grande distribution. Manutention legere.",
                company="Groupe Transports Dupont",
            ),
            offer(
                "Chauffeur Poids Lourd H/F",
                "Permis CE. Grande distribution. Manutention legere.",
                company="Sanders",
            ),
            offer(
                "Chauffeur Poids Lourd H/F",
                "Permis CE. Grande distribution.",
                company="Supplay",
            ),
            offer(
                "Chauffeur Hydrocureur H/F",
                "Permis C. Grande distribution.",
                company="Veolia",
            ),
            offer(
                "Chauffeur Hydrocureur H/F",
                "Permis C. Grande distribution.",
                company="Veolia Eau",
            ),
            offer(
                "Chauffeur Hydrocureur H/F",
                "Permis C. Grande distribution.",
                company="Veolia Assainissement",
            ),
        ]
        write_corpus(self.profile, rows)

    def test_generic_vocabulary_is_dropped(self) -> None:
        self._mixed_corpus()
        keywords = corpus_keywords.suggestions(["livreur", "chauffeur"], self.profile)
        joined = " ".join(keywords)
        # Présent dans toutes les offres : aucun pouvoir discriminant.
        self.assertNotIn("grande distribution", joined)
        # Un mot seul de description n'est jamais retenu (trop générique).
        self.assertNotIn("manutention", keywords)

    def test_single_company_keyword_is_dropped(self) -> None:
        self._mixed_corpus()
        keywords = corpus_keywords.suggestions(["livreur", "chauffeur"], self.profile)
        self.assertNotIn("hydrocureur", " ".join(keywords))
        # … alors que le vocabulaire partagé par plusieurs entreprises reste.
        self.assertTrue(any("poids lourd" in keyword for keyword in keywords), keywords)

    def test_limit_is_respected(self) -> None:
        self._mixed_corpus()
        keywords = corpus_keywords.suggestions(
            ["livreur", "chauffeur"], self.profile, limit=1
        )
        self.assertEqual(len(keywords), 1)

    def test_raw_file_is_used_as_fallback(self) -> None:
        self._mixed_corpus()
        (self.profile / "jobs_deduped.csv").rename(self.profile / "jobs_raw.csv")
        self.assertTrue(corpus_keywords.suggestions(["chauffeur"], self.profile))

    def test_missing_columns_do_not_crash(self) -> None:
        path = self.profile / "jobs_deduped.csv"
        path.write_text("title\nChauffeur livreur\n", encoding="utf-8")
        self.assertEqual(corpus_keywords.suggestions(["chauffeur"], self.profile), [])

    def test_typed_terms_are_not_repeated(self) -> None:
        self._mixed_corpus()
        keywords = corpus_keywords.suggestions(["livreur", "chauffeur"], self.profile)
        self.assertNotIn("chauffeur", keywords)
        self.assertNotIn("livreur", keywords)


if __name__ == "__main__":
    unittest.main()

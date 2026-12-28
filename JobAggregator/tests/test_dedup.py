"""Tests de la normalisation du texte et des clés de déduplication.

Lancer : python tests/test_dedup.py
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from dedup import dedup_key, extract_city, normalize_text


class NormalizeTextTests(unittest.TestCase):
    def test_accents_and_punctuation_are_removed(self) -> None:
        self.assertEqual(
            normalize_text("Ingénieur UNREAL & C++"), "ingenieur unreal et c"
        )
        self.assertEqual(
            normalize_text("Photogrammétrie  DRONE"), "photogrammetrie drone"
        )
        self.assertEqual(normalize_text("ÉTÉ"), "ete")

    def test_ligatures_and_barred_letters_are_transliterated(self) -> None:
        cases = {
            "cœur de métier": "coeur de metier",
            "CŒUR": "coeur",
            "œil": "oeil",
            "Lætitia": "laetitia",
            "Ægir": "aegir",
            "Straße": "strasse",
            "Ørsted": "orsted",
            "Łódź": "lodz",
            "Đà Nẵng": "da nang",
            "þing": "thing",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(normalize_text(value), expected)

    def test_ligature_and_plain_letters_are_equal(self) -> None:
        self.assertEqual(
            normalize_text("Cœur de métier"), normalize_text("Coeur de metier")
        )

    def test_empty_values(self) -> None:
        self.assertEqual(normalize_text(None), "")
        self.assertEqual(normalize_text("   "), "")
        self.assertEqual(normalize_text(42), "")


class DedupKeyTests(unittest.TestCase):
    def _row(self, **values: object) -> pd.Series:
        base: dict[str, object] = {"title": "", "company": "", "location": ""}
        base.update(values)
        return pd.Series(base, name=0)

    def test_ligatures_and_accents_share_the_same_key(self) -> None:
        with_ligature = self._row(
            title="Cœur de métier",
            company="Société Ægir",
            location="Château-Thierry, France",
        )
        plain = self._row(
            title="Coeur de metier",
            company="Societe Aegir",
            location="Chateau-Thierry, France",
        )

        self.assertEqual(dedup_key(with_ligature), dedup_key(plain))

    def test_city_keeps_its_ligature_as_letters(self) -> None:
        self.assertEqual(extract_city("Cœur de Ville, France"), "coeur de ville")


if __name__ == "__main__":
    unittest.main()

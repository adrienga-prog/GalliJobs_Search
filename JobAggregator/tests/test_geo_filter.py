"""Tests unitaires du filtre de distance (sans réseau).

Lancer : python tests/test_geo_filter.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import geo_filter

COORDINATES = {
    "Cergy": (49.04227, 2.045547),
    "Paris": (48.8566, 2.3522),
    "Lyon": (45.7640, 4.8357),
}


def fake_geocode(city: object):
    return COORDINATES.get(geo_filter.clean_city(city))


def make_jobs() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "title": "Paris",
                "location": "Paris, Île-de-France, France",
                "is_remote": False,
                "work_from_home_type": None,
            },
            {
                "title": "Lyon",
                "location": "Lyon, Auvergne-Rhône-Alpes, France",
                "is_remote": False,
                "work_from_home_type": None,
            },
            {
                "title": "Remote Lyon",
                "location": "Lyon, Auvergne-Rhône-Alpes, France",
                "is_remote": True,
                "work_from_home_type": "Télétravail complet",
            },
            {
                "title": "Unknown",
                "location": "Atlantide, France",
                "is_remote": False,
                "work_from_home_type": None,
            },
            {
                "title": "Hybrid Lyon",
                "location": "Lyon, Auvergne-Rhône-Alpes, France",
                "is_remote": False,
                "work_from_home_type": "Hybride",
            },
            {
                "title": "Hybrid Paris",
                "location": "Paris, Île-de-France, France",
                "is_remote": False,
                "work_from_home_type": "Télétravail partiel",
            },
        ]
    )


class GeoFilterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._reference = config.REFERENCE_CITY
        self._distance = config.DISTANCE_KM
        self._ignore_hybrid = config.DISTANCE_IGNORE_HYBRID
        self._geo_exclusions = list(config.GEO_EXCLUSIONS)
        self._international = config.INTERNATIONAL
        config.REFERENCE_CITY = "Cergy"
        config.DISTANCE_KM = 50
        config.DISTANCE_IGNORE_HYBRID = False
        config.GEO_EXCLUSIONS = []
        config.INTERNATIONAL = False

    def tearDown(self) -> None:
        config.REFERENCE_CITY = self._reference
        config.DISTANCE_KM = self._distance
        config.DISTANCE_IGNORE_HYBRID = self._ignore_hybrid
        config.GEO_EXCLUSIONS = self._geo_exclusions
        config.INTERNATIONAL = self._international

    def test_clean_city(self) -> None:
        self.assertEqual(
            geo_filter.clean_city("Issy-les-Moulineaux, Île-de-France, France"),
            "Issy-les-Moulineaux",
        )
        self.assertEqual(geo_filter.clean_city("Cergy (95)"), "Cergy")
        self.assertEqual(geo_filter.clean_city("Lille 59000"), "Lille")
        self.assertEqual(geo_filter.clean_city("Greater Lyon Area"), "Lyon")
        self.assertEqual(geo_filter.clean_city(""), "")
        self.assertEqual(geo_filter.clean_city(None), "")

    def test_haversine_paris_lyon(self) -> None:
        distance = geo_filter.haversine_km(COORDINATES["Paris"], COORDINATES["Lyon"])
        self.assertAlmostEqual(distance, 391.5, delta=1.5)

    def test_remote_detection(self) -> None:
        self.assertTrue(geo_filter.is_remote_job(pd.Series({"is_remote": True})))
        self.assertTrue(
            geo_filter.is_remote_job(
                pd.Series({"is_remote": False, "work_from_home_type": "Télétravail complet"})
            )
        )
        self.assertFalse(
            geo_filter.is_remote_job(
                pd.Series({"is_remote": False, "work_from_home_type": "Télétravail partiel"})
            )
        )
        self.assertFalse(
            geo_filter.is_remote_job(
                pd.Series({"is_remote": False, "work_from_home_type": "Hybride"})
            )
        )
        self.assertFalse(geo_filter.is_remote_job(pd.Series({"is_remote": None})))

    def test_classify_location_zones(self) -> None:
        cases = {
            "Paris, Île-de-France, France": "metropole",
            "Paris 1er, 75, France": "metropole",
            "Paris 17 - 75": "metropole",
            "Lille - 59": "metropole",
            "Meudon (92)": "metropole",
            "France": "metropole",
            "France métropolitaine": "metropole",
            "Greater Paris Metropolitan Region": "metropole",
            "Pays de la Loire, France": "metropole",
            "Ajaccio, 2A, France": "corse",
            "Ajaccio 20000": "corse",
            "Bastia, France": "corse",
            "Porto-Vecchio, France": "corse",
            "Corse": "corse",
            "Mamoudzou, 976, France": "dom_tom",
            "Mamoudzou": "dom_tom",
            "Saint-Denis, 974, France": "dom_tom",
            "La Réunion, France": "dom_tom",
            "Fort-de-France, Martinique": "dom_tom",
            "Saint-Denis, 93200, France": "metropole",
            "Monaco 98000": None,
            "Genève, Suisse": None,
            "Atlantide": None,
            "": None,
        }
        for location, expected in cases.items():
            with self.subTest(location=location):
                self.assertEqual(geo_filter.classify_location(location), expected)

    def test_location_exclusions(self) -> None:
        jobs = pd.DataFrame(
            [
                {"title": "Paris", "location": "Paris, France"},
                {"title": "Ajaccio", "location": "Ajaccio, 2A, France"},
                {"title": "Mamoudzou", "location": "Mamoudzou, 976, France"},
                {"title": "Unknown", "location": "Atlantide"},
                {"title": "Réunion", "location": "Saint-Denis, 974, France"},
            ]
        )
        config.GEO_EXCLUSIONS = ["dom_tom", "corse"]
        result = geo_filter.apply_location_exclusions(jobs)

        self.assertEqual(sorted(result["title"].tolist()), ["Paris", "Unknown"])
        zones = dict(zip(result["title"], result["geo_zone"], strict=True))
        self.assertEqual(zones["Paris"], "metropole")
        self.assertTrue(pd.isna(zones["Unknown"]))

    def test_international_location_detection(self) -> None:
        self.assertTrue(
            geo_filter.is_international_location("Berlin, Allemagne")
        )
        self.assertTrue(geo_filter.is_international_location("London, UK"))
        self.assertTrue(geo_filter.is_international_location("Austin, TX, USA"))
        self.assertFalse(geo_filter.is_international_location("Paris, France"))
        self.assertFalse(geo_filter.is_international_location("Lyon"))
        self.assertFalse(geo_filter.is_international_location("Remote"))
        self.assertFalse(geo_filter.is_international_location("Atlantide"))

    def test_ignore_international_exclusion(self) -> None:
        jobs = pd.DataFrame(
            [
                {"title": "Paris", "location": "Paris, France"},
                {"title": "Berlin", "location": "Berlin, Allemagne"},
                {"title": "Unknown", "location": "Atlantide"},
            ]
        )
        config.GEO_EXCLUSIONS = ["international"]
        result = geo_filter.apply_location_exclusions(jobs)

        self.assertEqual(sorted(result["title"].tolist()), ["Paris", "Unknown"])

    def test_no_location_exclusion_keeps_everything(self) -> None:
        jobs = pd.DataFrame([{"title": "Paris", "location": "Paris, France"}])
        result = geo_filter.apply_location_exclusions(jobs)
        self.assertEqual(len(result), 1)
        self.assertNotIn("geo_zone", result.columns)

    def test_international_search_ignores_location_exclusions(self) -> None:
        jobs = pd.DataFrame(
            [
                {"title": "Mamoudzou", "location": "Mamoudzou, 976, France"},
                {"title": "Berlin", "location": "Berlin, Allemagne"},
            ]
        )
        config.GEO_EXCLUSIONS = ["dom_tom"]
        config.INTERNATIONAL = True
        result = geo_filter.apply_location_exclusions(jobs)
        self.assertEqual(len(result), 2)

    @mock.patch.object(geo_filter, "geocode_city", side_effect=fake_geocode)
    def test_distance_filter_applies_location_exclusions(
        self, _geocode: mock.Mock
    ) -> None:
        jobs = pd.DataFrame(
            [
                {
                    "title": "Paris",
                    "location": "Paris, France",
                    "is_remote": False,
                    "work_from_home_type": None,
                },
                {
                    "title": "Ajaccio",
                    "location": "Ajaccio, 2A, France",
                    "is_remote": False,
                    "work_from_home_type": None,
                },
                {
                    "title": "Mamoudzou",
                    "location": "Mamoudzou, 976, France",
                    "is_remote": False,
                    "work_from_home_type": None,
                },
            ]
        )
        config.DISTANCE_KM = 2000
        config.GEO_EXCLUSIONS = ["dom_tom", "corse"]
        result = geo_filter.apply_distance_filter(jobs)

        self.assertEqual(result["title"].tolist(), ["Paris"])

    @mock.patch.object(geo_filter, "geocode_city", side_effect=fake_geocode)
    def test_distance_filter(self, _geocode: mock.Mock) -> None:
        result = geo_filter.apply_distance_filter(make_jobs())

        self.assertEqual(
            sorted(result["title"].tolist()),
            ["Hybrid Paris", "Paris", "Remote Lyon", "Unknown"],
        )
        statuses = dict(zip(result["title"], result["geo_status"], strict=True))
        self.assertEqual(statuses["Paris"], "dans_rayon")
        self.assertEqual(statuses["Hybrid Paris"], "hybride_dans_rayon")
        self.assertEqual(statuses["Remote Lyon"], "teletravail")
        self.assertEqual(statuses["Unknown"], "ville_inconnue")

        paris = result.loc[result["title"] == "Paris", "distance_km"].iloc[0]
        self.assertAlmostEqual(paris, 31.0, delta=2.0)
        remote = result.loc[result["title"] == "Remote Lyon", "distance_km"].iloc[0]
        self.assertTrue(pd.isna(remote))

    @mock.patch.object(geo_filter, "geocode_city", side_effect=fake_geocode)
    def test_hybrid_can_ignore_distance(self, _geocode: mock.Mock) -> None:
        config.DISTANCE_IGNORE_HYBRID = True
        result = geo_filter.apply_distance_filter(make_jobs())

        self.assertIn("Hybrid Lyon", result["title"].tolist())
        status = result.loc[result["title"] == "Hybrid Lyon", "geo_status"].iloc[0]
        self.assertEqual(status, "hybride_ignore")

    @mock.patch.object(geo_filter, "geocode_city", return_value=None)
    def test_unknown_reference_keeps_everything(self, _geocode: mock.Mock) -> None:
        result = geo_filter.apply_distance_filter(make_jobs())

        self.assertEqual(len(result), len(make_jobs()))
        self.assertTrue((result["geo_status"] == "reference_inconnue").all())
        self.assertTrue(result["distance_km"].isna().all())


class CacheSaveTests(unittest.TestCase):
    """Écriture du cache : repli quand le remplacement atomique est verrouillé."""

    def setUp(self) -> None:
        self._cache_file = config.GEO_CACHE_FILE
        self._cache = geo_filter._CACHE
        self._tmp = tempfile.TemporaryDirectory()
        config.GEO_CACHE_FILE = Path(self._tmp.name) / "geo_cache.json"
        geo_filter._CACHE = {
            "paris": {"lat": 48.8566, "lon": 2.3522, "label": "Paris"}
        }

    def tearDown(self) -> None:
        config.GEO_CACHE_FILE = self._cache_file
        geo_filter._CACHE = self._cache
        self._tmp.cleanup()

    def _temp_files(self) -> list[Path]:
        return list(config.GEO_CACHE_FILE.parent.glob("geo_cache.*.tmp"))

    def test_atomic_save(self) -> None:
        geo_filter._save_cache()

        data = json.loads(config.GEO_CACHE_FILE.read_text(encoding="utf-8"))
        self.assertEqual(data["paris"]["lat"], 48.8566)
        self.assertEqual(self._temp_files(), [])

    @mock.patch.object(geo_filter.time, "sleep", return_value=None)
    def test_direct_write_when_replace_is_locked(self, _sleep: mock.Mock) -> None:
        # Simule un fichier verrouillé par un antivirus / un éditeur.
        with mock.patch(
            "pathlib.Path.replace",
            side_effect=PermissionError(13, "Accès refusé"),
        ):
            geo_filter._save_cache()

        data = json.loads(config.GEO_CACHE_FILE.read_text(encoding="utf-8"))
        self.assertEqual(data["paris"]["lon"], 2.3522)
        self.assertEqual(self._temp_files(), [])


class GeocodeRetryTests(unittest.TestCase):
    """Géocodage réseau : nouvelle tentative puis mémorisation des échecs."""

    def setUp(self) -> None:
        self._cache = geo_filter._CACHE
        self._failed = set(geo_filter._FAILED)
        geo_filter._CACHE = {}
        geo_filter._FAILED.clear()

    def tearDown(self) -> None:
        geo_filter._CACHE = self._cache
        geo_filter._FAILED.clear()
        geo_filter._FAILED.update(self._failed)

    @mock.patch.object(geo_filter.time, "sleep", return_value=None)
    def test_failure_is_retried_once_then_memoized(self, _sleep: mock.Mock) -> None:
        with mock.patch.object(
            geo_filter.requests, "get", side_effect=requests.Timeout("timeout")
        ) as get:
            self.assertIsNone(geo_filter.geocode_city("Montgeron"))
            self.assertIsNone(geo_filter.geocode_city("Montgeron"))

        # Deux tentatives au premier appel, aucune au second.
        self.assertEqual(get.call_count, 2)
        self.assertIn("montgeron", geo_filter._FAILED)

    @mock.patch.object(geo_filter.time, "sleep", return_value=None)
    def test_second_attempt_succeeds(self, _sleep: mock.Mock) -> None:
        response = mock.Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "features": [
                {
                    "geometry": {"coordinates": [2.0, 48.0]},
                    "properties": {"label": "Montgeron"},
                }
            ]
        }
        with mock.patch.object(
            geo_filter.requests,
            "get",
            side_effect=[requests.Timeout("timeout"), response],
        ) as get, mock.patch.object(geo_filter, "_save_cache"):
            self.assertEqual(geo_filter.geocode_city("Montgeron"), (48.0, 2.0))

        self.assertEqual(get.call_count, 2)
        self.assertNotIn("montgeron", geo_filter._FAILED)


class GeocodeRefusedQueryTests(unittest.TestCase):
    """Requêtes refusées par l'API : pas d'avertissement, résultat mémorisé."""

    def setUp(self) -> None:
        self._cache = geo_filter._CACHE
        self._failed = set(geo_filter._FAILED)
        geo_filter._CACHE = {}
        geo_filter._FAILED.clear()

    def tearDown(self) -> None:
        geo_filter._CACHE = self._cache
        geo_filter._FAILED.clear()
        geo_filter._FAILED.update(self._failed)

    def test_short_name_is_not_sent_to_the_api(self) -> None:
        """« Eu » (deux caractères) déclencherait un HTTP 400 : on l'ignore."""
        with mock.patch.object(geo_filter.requests, "get") as get:
            self.assertIsNone(geo_filter.geocode_city("Eu"))

        get.assert_not_called()
        self.assertIn("eu", geo_filter._FAILED)

    @mock.patch.object(geo_filter.time, "sleep", return_value=None)
    def test_http_400_is_memoized_without_warning(self, _sleep: mock.Mock) -> None:
        error = requests.HTTPError("400 Client Error")
        error.response = mock.Mock(status_code=400)
        response = mock.Mock()
        response.raise_for_status.side_effect = error
        with (
            mock.patch.object(
                geo_filter.requests, "get", return_value=response
            ) as get,
            mock.patch.object(geo_filter, "_save_cache"),
            mock.patch.object(geo_filter.logger, "warning") as warning,
        ):
            self.assertIsNone(geo_filter.geocode_city("Montgeron"))

        self.assertEqual(get.call_count, 1)
        warning.assert_not_called()
        self.assertIsNone(geo_filter._CACHE["montgeron"]["lat"])


if __name__ == "__main__":
    unittest.main()

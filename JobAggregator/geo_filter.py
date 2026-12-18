"""geo_filter.py — Étape 3b : exclusions géographiques et filtre de distance.

Retire d'abord les offres des zones cochées (DOM-TOM, France métropolitaine
hors Corse, Corse), puis calcule la distance entre la ville de référence du
profil et la ville de chaque offre restante.

Règles :
    - zone exclue dans l'interface          -> offre retirée ;
    - zone inconnue ou étrangère            -> offre conservée (fail-open) ;
    - offre en télétravail complet          -> distance ignorée ;
    - offre hybride/partielle               -> soumise à la distance
      (config.DISTANCE_IGNORE_HYBRID = True pour l'ignorer aussi) ;
    - ville de l'offre introuvable          -> offre conservée (fail-open) ;
    - ville de référence introuvable        -> filtre ignoré + avertissement.

Géocodage : API officielle française api-adresse.data.gouv.fr,
avec cache local data/geo_cache.json.

Appelé par main.py après filters.py.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import time

import pandas as pd
import requests

import config
from dedup import normalize_text

logger = logging.getLogger(__name__)

GEO_API = "https://api-adresse.data.gouv.fr/search/"
# (délai de connexion, délai de lecture) en secondes.
GEO_TIMEOUT = (5, 10)
# Une nouvelle tentative après une erreur réseau / un délai dépassé.
GEO_RETRY_WAIT = 0.5
_CACHE: dict[str, dict] | None = None
# Villes dont le géocodage a échoué pendant ce passage : inutile de
# réinterroger l'API pour chacune des offres qui les mentionnent.
_FAILED: set[str] = set()

# Zones géographiques proposées dans l'interface (Recherche → Exclusions).
# La Corse est distincte de la métropole : les trois zones ne sont jamais
# cumulées, l'interface en autorise deux au maximum.
_DOM_TOM_KEYWORDS = (
    "dom tom",
    "outre mer",
    "guadeloupe",
    "martinique",
    "guyane",
    "la reunion",
    "reunion",
    "mayotte",
    "saint pierre et miquelon",
    "saint barthelemy",
    "wallis et futuna",
    "wallis",
    "futuna",
    "polynesie francaise",
    "polynesie",
    "nouvelle caledonie",
    "caledonie",
    "terres australes",
    "taaf",
    "tahiti",
)
_DOM_TOM_CITIES = (
    "mamoudzou",
    "pointe a pitre",
    "basse terre",
    "fort de france",
    "le lamentin",
    "cayenne",
    "kourou",
    "saint laurent du maroni",
    "noumea",
    "papeete",
    "mata utu",
)
_CORSE_KEYWORDS = (
    "corse",
    "corsica",
    "ajaccio",
    "bastia",
    "porto vecchio",
    "corte",
    "bonifacio",
    "calvi",
    "propriano",
    "sartene",
    "ile rousse",
    "biguglia",
    "borgo",
    "ghisonaccia",
    "prunelli",
    "piana",
    "cargese",
    "aleria",
    "folelli",
    "ventiseri",
    "ojetta",
    "serra di ferro",
    "porticcio",
    "santa maria di lota",
    "pietrosella",
    "grosseto prugna",
)
_METROPOLE_REGIONS = (
    "ile de france",
    "auvergne rhone alpes",
    "provence alpes cote d azur",
    "occitanie",
    "nouvelle aquitaine",
    "bretagne",
    "brittany",
    "normandie",
    "hauts de france",
    "grand est",
    "pays de la loire",
    "centre val de loire",
    "bourgogne franche comte",
    "alsace",
    "aquitaine",
    "auvergne",
    "languedoc roussillon",
    "limousin",
    "picardie",
    "poitou charentes",
    "champagne ardenne",
    "franche comte",
    "rhone alpes",
    "midi pyrenees",
    "nord pas de calais",
    "basse normandie",
    "haute normandie",
    "lorraine",
)
# Certaines sources indiquent le département sans pays ni code postal
# (ex. « Rognac, Bouches-du-Rhône »). Les noms de la Corse et de l'outre-mer
# restent traités par les listes précédentes.
_METROPOLE_DEPARTMENTS = (
    "ain",
    "aisne",
    "allier",
    "alpes de haute provence",
    "hautes alpes",
    "alpes maritimes",
    "ardeche",
    "ardennes",
    "ariege",
    "aube",
    "aude",
    "aveyron",
    "bouches du rhone",
    "calvados",
    "cantal",
    "charente",
    "charente maritime",
    "cher",
    "correze",
    "cote d or",
    "cotes d armor",
    "creuse",
    "dordogne",
    "doubs",
    "drome",
    "eure",
    "eure et loir",
    "finistere",
    "gard",
    "haute garonne",
    "gers",
    "gironde",
    "herault",
    "ille et vilaine",
    "indre",
    "indre et loire",
    "isere",
    "jura",
    "landes",
    "loir et cher",
    "loire",
    "haute loire",
    "loire atlantique",
    "loiret",
    "lot",
    "lot et garonne",
    "lozere",
    "maine et loire",
    "manche",
    "marne",
    "haute marne",
    "mayenne",
    "meurthe et moselle",
    "meuse",
    "morbihan",
    "moselle",
    "nievre",
    "nord",
    "oise",
    "orne",
    "pas de calais",
    "puy de dome",
    "pyrenees atlantiques",
    "hautes pyrenees",
    "pyrenees orientales",
    "bas rhin",
    "haut rhin",
    "rhone",
    "haute saone",
    "saone et loire",
    "sarthe",
    "savoie",
    "haute savoie",
    "paris",
    "seine maritime",
    "seine et marne",
    "yvelines",
    "deux sevres",
    "somme",
    "tarn",
    "tarn et garonne",
    "var",
    "vaucluse",
    "vendee",
    "vienne",
    "haute vienne",
    "vosges",
    "yonne",
    "territoire de belfort",
    "essonne",
    "hauts de seine",
    "seine saint denis",
    "val de marne",
    "val d oise",
)
_METROPOLE_CITIES = (
    "paris",
    "marseille",
    "lyon",
    "toulouse",
    "nice",
    "nantes",
    "montpellier",
    "strasbourg",
    "bordeaux",
    "lille",
    "rennes",
    "reims",
    "toulon",
    "saint etienne",
    "le havre",
    "grenoble",
    "dijon",
    "angers",
    "nimes",
    "villeurbanne",
    "clermont ferrand",
    "le mans",
    "aix en provence",
    "brest",
    "tours",
    "amiens",
    "limoges",
    "annecy",
    "perpignan",
    "metz",
    "besancon",
    "orleans",
    "rouen",
    "mulhouse",
    "caen",
    "nancy",
    "argenteuil",
    "montreuil",
    "roubaix",
    "tourcoing",
    "avignon",
    "poitiers",
    "nanterre",
    "creteil",
    "versailles",
    "pau",
    "la rochelle",
    "calais",
    "cannes",
    "antibes",
    "saint nazaire",
    "mericnac",
)


def _load_cache() -> dict:
    global _CACHE
    if _CACHE is not None:
        return _CACHE

    if config.GEO_CACHE_FILE.exists():
        try:
            data = json.loads(config.GEO_CACHE_FILE.read_text(encoding="utf-8"))
            _CACHE = data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            _CACHE = {}
    else:
        _CACHE = {}
    return _CACHE


def _save_cache() -> None:
    """Enregistre le cache (atomique, avec repli si le fichier est verrouillé).

    ``Path.replace`` échoue avec un accès refusé si un autre programme lit ou
    indexe ``geo_cache.json`` à cet instant (antivirus, éditeur, autre
    collecte). On réessaie quelques fois, puis on écrit directement : le cache
    est de toute façon reconstruit s'il devient illisible.
    """
    if _CACHE is None:
        return
    config.GEO_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)

    payload = json.dumps(_CACHE, ensure_ascii=False, indent=2) + "\n"
    # Nom unique : plusieurs profils peuvent collecter en parallèle.
    temporary = config.GEO_CACHE_FILE.with_suffix(f".{os.getpid()}.tmp")
    last_error: OSError | None = None

    for attempt in range(1, 5):
        try:
            temporary.write_text(payload, encoding="utf-8")
            temporary.replace(config.GEO_CACHE_FILE)
            return
        except OSError as exc:
            last_error = exc
            time.sleep(0.2 * attempt)

    try:
        temporary.unlink(missing_ok=True)
    except OSError:
        pass

    try:
        config.GEO_CACHE_FILE.write_text(payload, encoding="utf-8")
        logger.info(
            "Cache de géocodage enregistré (écriture directe : %s).", last_error
        )
    except OSError as exc:
        logger.warning(
            "Cache de géocodage non enregistré (%s).", last_error or exc
        )


def clean_city(value: object) -> str:
    """'Issy-les-Moulineaux, Île-de-France, France' -> 'Issy-les-Moulineaux'.

    Accepte aussi 'Cergy (95)' et 'Lille 59000' : le code postal ou le
    département entre parenthèses est retiré.
    """
    if not isinstance(value, str):
        return ""
    city = value.split(",")[0].strip()
    city = re.sub(r"\([^)]*\)", " ", city)
    city = re.sub(r"\b\d{5}\b", " ", city)
    # APEC : "Lille - 59", "Paris 17 - 75" -> ville.
    city = re.sub(r"\s*-\s*(?:\d{2,3}|2A|2B)\s*$", "", city)
    # LinkedIn : "Greater Lyon Area", "Paris Metropolitan Area" -> ville.
    city = re.sub(
        r"^(?:greater\s+)?(.+?)\s+(?:metropolitan\s+)?area$",
        r"\1",
        city,
        flags=re.IGNORECASE,
    )
    return re.sub(r"\s+", " ", city).strip(" -")


def _contains_keyword(text: str, keywords: tuple[str, ...]) -> bool:
    return any(re.search(rf"\b{re.escape(word)}\b", text) for word in keywords)


def classify_location(value: object) -> str | None:
    """Classe une localisation d'offre en zone géographique française.

    Renvoie ``"dom_tom"``, ``"metropole"``, ``"corse"`` ou ``None`` lorsque la
    zone ne peut pas être identifiée. La Corse est distincte de la métropole ;
    les localisations inconnues restent conservées (fail-open).
    """
    text = normalize_text(value)
    if not text:
        return None

    # Outre-mer : codes postaux 97xxx/98xxx, noms de régions et villes
    # suffisamment caractéristiques pour éviter les ambiguïtés de type
    # « Saint-Denis » (métropole ou La Réunion).
    if re.search(r"\b(?:97[1-8]|98[4-8])(?:\d{2})?\b", text):
        return "dom_tom"
    if _contains_keyword(text, _DOM_TOM_KEYWORDS):
        return "dom_tom"
    if _contains_keyword(text, _DOM_TOM_CITIES):
        return "dom_tom"

    # Corse : code département 2A/2B, codes postaux 20xxx et villes corses.
    if re.search(r"\b2[ab]\b", text):
        return "corse"
    if re.search(r"\b20\d{3}\b", text):
        return "corse"
    if _contains_keyword(text, _CORSE_KEYWORDS):
        return "corse"

    # Métropole : indication pays/région, code postal métropolitain, grande
    # ville ou code département en fin de localisation.
    if re.search(r"\bfrance\b", text):
        return "metropole"
    if re.search(r"\b(?:0[1-9]|[1-8]\d|9[0-5])\d{3}\b", text):
        return "metropole"
    if re.search(r"(?:^|\s)(?:0[1-9]|[1-8]\d|9[0-5])(?:\s|$)", text):
        return "metropole"
    if _contains_keyword(text, _METROPOLE_REGIONS):
        return "metropole"
    if _contains_keyword(text, _METROPOLE_DEPARTMENTS):
        return "metropole"
    if _contains_keyword(text, _METROPOLE_CITIES):
        return "metropole"
    return None


_INTERNATIONAL_COUNTRY_NAMES = {
    normalize_text(label) for label in config.INDEED_COUNTRY_LABELS.values()
}
_INTERNATIONAL_COUNTRY_NAMES.update(
    {
        "usa",
        "united states",
        "united states of america",
        "uk",
        "united kingdom",
        "great britain",
        "england",
        "scotland",
        "wales",
        "ireland",
        "canada",
        "australia",
        "new zealand",
        "germany",
        "spain",
        "italy",
        "belgium",
        "switzerland",
        "netherlands",
        "luxembourg",
        "portugal",
        "poland",
        "romania",
        "morocco",
        "tunisia",
        "algeria",
        "malaysia",
        "singapore",
        "japan",
        "china",
        "india",
        "brazil",
        "mexico",
        "south africa",
        "europe",
        "emea",
        "worldwide",
        "remote worldwide",
    }
)
_INTERNATIONAL_COUNTRY_CODES = {
    "us",
    "usa",
    "uk",
    "gb",
    "ca",
    "au",
    "nz",
    "de",
    "es",
    "it",
    "be",
    "ch",
    "nl",
    "lu",
    "pt",
    "ie",
    "pl",
    "ro",
    "ma",
    "tn",
    "dz",
    "my",
    "sg",
    "jp",
    "cn",
    "in",
    "br",
    "mx",
    "za",
}


def is_international_location(value: object) -> bool:
    """True si la localisation désigne clairement un lieu hors de France.

    Une zone française reconnue n'est jamais internationale. Les localisations
    vides, « Remote » ou inconnues restent hors de ce filtre (fail-open).
    """
    text = normalize_text(value)
    if not text or text in {"remote", "teletravail"}:
        return False
    if classify_location(value):
        return False

    parts = [
        normalize_text(part)
        for part in str(value).split(",")
        if normalize_text(part)
    ]
    for part in parts[-2:]:
        if part in _INTERNATIONAL_COUNTRY_NAMES or part in _INTERNATIONAL_COUNTRY_CODES:
            return True
    return False


def geocode_city(city: object) -> tuple[float, float] | None:
    """Coordonnées (latitude, longitude) d'une ville française."""
    name = clean_city(city)
    key = normalize_text(name)
    if not key or key == "france":
        return None
    if len(name) < 3:
        # L'API d'adressage refuse les requêtes de moins de trois caractères
        # (HTTP 400) : la ville reste non géocodée, sans avertissement.
        _FAILED.add(key)
        return None

    if key in _FAILED:
        return None

    cache = _load_cache()
    entry = cache.get(key)
    if isinstance(entry, dict):
        if entry.get("lat") is None or entry.get("lon") is None:
            return None
        return (float(entry["lat"]), float(entry["lon"]))

    features: list[dict] | None = None
    last_error: Exception | None = None
    for attempt in (1, 2):
        try:
            response = requests.get(
                GEO_API,
                params={"q": name, "type": "municipality", "limit": 1},
                timeout=GEO_TIMEOUT,
            )
            response.raise_for_status()
            payload = response.json()
            features = (
                payload.get("features", []) if isinstance(payload, dict) else []
            )
            break
        except requests.HTTPError as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status == 400:
                # Nom refusé par l'API (ambigu ou trop court) : la ville est
                # considérée comme introuvable et mémorisée, sans avertissement.
                cache[key] = {"lat": None, "lon": None, "label": None}
                _save_cache()
                return None
            last_error = exc
            if attempt == 1:
                time.sleep(GEO_RETRY_WAIT)
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt == 1:
                time.sleep(GEO_RETRY_WAIT)

    if features is None:
        # Échec (réseau, délai dépassé, réponse illisible) : on mémorise la
        # ville pour ce passage afin de ne pas interroger l'API une fois par
        # offre. Les offres concernées restent conservées (fail-open).
        _FAILED.add(key)
        logger.warning("Géocodage impossible pour %r (%s)", name, last_error)
        return None

    if not features:
        cache[key] = {"lat": None, "lon": None, "label": None}
        _save_cache()
        return None

    feature = features[0]
    lon, lat = feature["geometry"]["coordinates"][:2]
    cache[key] = {
        "lat": lat,
        "lon": lon,
        "label": feature.get("properties", {}).get("label"),
    }
    _save_cache()
    return (float(lat), float(lon))


def haversine_km(
    point_a: tuple[float, float], point_b: tuple[float, float]
) -> float:
    """Distance à vol d'oiseau entre deux points (lat, lon), en km."""
    lat1, lon1 = point_a
    lat2, lon2 = point_b
    radius = 6371.0088

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    h = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * radius * math.asin(math.sqrt(h))


def _is_truthy_remote(value: object) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"true", "oui", "1"}
    if value is None:
        return False
    try:
        # Les stubs pandas restreignent isna() aux scalaires, alors qu'à
        # l'exécution pandas accepte n'importe quel objet (listes, etc.).
        if pd.isna(value):  # type: ignore[arg-type]
            return False
    except (TypeError, ValueError):
        pass
    return bool(value)


def is_remote_job(row: pd.Series) -> bool:
    """True si l'offre est en télétravail complet (pas hybride)."""
    wfh = normalize_text(row.get("work_from_home_type"))

    if "hybrid" in wfh or "partiel" in wfh or "partial" in wfh:
        return False
    if any(
        keyword in wfh
        for keyword in ("remote", "teletravail", "work from home", "travail a distance")
    ):
        return True
    return _is_truthy_remote(row.get("is_remote"))


def is_hybrid_job(row: pd.Series) -> bool:
    """True si l'offre est hybride/partiellement en télétravail."""
    wfh = normalize_text(row.get("work_from_home_type"))
    return "hybrid" in wfh or "partiel" in wfh or "partial" in wfh


def apply_location_exclusions(jobs: pd.DataFrame) -> pd.DataFrame:
    """Retire les offres des zones cochées dans « Exclusions géographiques ».

    Les zones inconnues restent conservées (fail-open). « Ignorer
    international » retire les offres dont la localisation désigne clairement
    un pays étranger. Sans zone sélectionnée, le tableau est renvoyé inchangé
    (hors copie défensive).
    """
    selected = {
        zone for zone in getattr(config, "GEO_EXCLUSIONS", []) if zone
    }
    if (
        jobs.empty
        or not selected
        or getattr(config, "INTERNATIONAL", False)
    ):
        return jobs.copy()

    ignore_international = "international" in selected
    zones: list[str | None] = []
    keep: list[bool] = []
    examples: list[tuple[object, object, str]] = []
    for _, row in jobs.iterrows():
        zone = classify_location(row.get("location"))
        international = ignore_international and is_international_location(
            row.get("location")
        )
        zones.append("international" if international else zone)
        excluded = zone in selected or international
        keep.append(not excluded)
        if excluded and len(examples) < 5:
            examples.append(
                (
                    row.get("title"),
                    row.get("location"),
                    "international" if international else str(zone),
                )
            )

    result = jobs.copy()
    result["geo_zone"] = pd.Series(zones, index=result.index)
    result = result[pd.Series(keep, index=result.index)].reset_index(drop=True)

    logger.info(
        "Exclusions géographiques : %s -> %s offre(s) retirée(s) sur %s",
        ", ".join(sorted(selected)),
        len(jobs) - len(result),
        len(jobs),
    )
    for title, location, zone in examples:
        logger.info("  exclue (%s) | %r | %r", zone, title, location)

    return result  # type: ignore[return-value]


def apply_distance_filter(jobs: pd.DataFrame) -> pd.DataFrame:
    """Ajoute la distance et retire les offres hors rayon (hors télétravail)."""
    if jobs.empty:
        return jobs.copy()

    jobs = apply_location_exclusions(jobs)
    if jobs.empty:
        result = jobs.copy()
        result["distance_km"] = pd.NA
        result["geo_status"] = "exclu_geo"
        return result

    reference_city = config.REFERENCE_CITY
    reference = geocode_city(reference_city)
    if reference is None:
        logger.warning(
            "Distance : ville de référence introuvable (%r), filtre ignoré.",
            reference_city,
        )
        result = jobs.copy()
        result["distance_km"] = pd.NA
        result["geo_status"] = "reference_inconnue"
        return result

    max_km = config.DISTANCE_KM
    distances: list[float | None] = []
    statuses: list[str] = []
    keep: list[bool] = []
    outside_examples: list[tuple[object, object, float]] = []

    for _, row in jobs.iterrows():
        if is_remote_job(row):
            distance = None
            status = "teletravail"
            should_keep = True
        elif is_hybrid_job(row) and config.DISTANCE_IGNORE_HYBRID:
            distance = None
            status = "hybride_ignore"
            should_keep = True
        else:
            coords = geocode_city(row.get("location"))
            if coords is None:
                distance = None
                status = "ville_inconnue"
                should_keep = True
            else:
                distance = round(haversine_km(reference, coords), 1)
                should_keep = distance <= max_km
                hybrid = is_hybrid_job(row)
                status = ("hybride_" if hybrid else "") + (
                    "dans_rayon" if should_keep else "hors_rayon"
                )
                if not should_keep and len(outside_examples) < 5:
                    outside_examples.append(
                        (row.get("title"), row.get("location"), distance)
                    )

        distances.append(distance)
        statuses.append(status)
        keep.append(should_keep)

    result = jobs.copy()
    result["distance_km"] = pd.Series(distances, index=result.index)
    result["geo_status"] = pd.Series(statuses, index=result.index)
    result = result[pd.Series(keep, index=result.index)].reset_index(drop=True)

    counts = pd.Series(statuses).value_counts().to_dict()
    logger.info(
        "Distance : référence=%r (%s km) -> %s offre(s) conservée(s) sur %s | %s",
        reference_city,
        max_km,
        len(result),
        len(jobs),
        counts,
    )
    for title, location, distance in outside_examples:
        logger.info("  hors rayon | %r | %r | %.1f km", title, location, distance)

    # Les stubs pandas ne savent pas qu'un masque booléen renvoie un DataFrame.
    return result  # type: ignore[return-value]

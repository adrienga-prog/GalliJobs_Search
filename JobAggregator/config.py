"""config.py — Tous les réglages du projet.

Les valeurs par défaut vivent ici. Chaque profil de recherche
(data/profiles/<profil>/) possède son propre settings.json, qui surcharge ces
valeurs. Le profil actif est choisi avec --profile (main.py) ou dans
l'interface web (webapp.py).
"""

import json
import os
import re
import unicodedata
from pathlib import Path

# ---------------------------------------------------------------------------
# Chemins du projet
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent  # dossier JobAggregator/

DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"
# Journal de développement permanent, à la racine de l'installation : il reste
# lisible même quand l'interface a été tuée par une mise à jour ou un plantage.
DEV_LOG_DIR = BASE_DIR.parent / "logdev_temp"
DEV_LOG_FILE = DEV_LOG_DIR / "gallijobs.log"
PROFILES_DIR = DATA_DIR / "profiles"
GEO_CACHE_FILE = DATA_DIR / "geo_cache.json"
# Cookie APEC commun à tous les profils (comme les proxys) : il ne dépend pas
# de la recherche et change souvent, inutile de le dupliquer par profil.
APEC_COOKIE_FILE = DATA_DIR / "apec_cookie.txt"
# Profils favoris communs à l'installation (les quatre premiers créés au départ).
FAVORITE_PROFILES_FILE = DATA_DIR / "favorite_profiles.json"

DEFAULT_PROFILE = "exemple"
PROFILE_NAME = DEFAULT_PROFILE
PROFILE_DIR = PROFILES_DIR / DEFAULT_PROFILE
# Profil actif mémorisé entre deux lancements (interface web).
ACTIVE_PROFILE_FILE = DATA_DIR / "active_profile.txt"

JOBS_RAW_CSV = PROFILE_DIR / "jobs_raw.csv"
JOBS_DEDUPED_CSV = PROFILE_DIR / "jobs_deduped.csv"
JOBS_FILTERED_CSV = PROFILE_DIR / "jobs_filtered.csv"
JOBS_SEEN_JSON = PROFILE_DIR / "jobs_seen.json"
SETTINGS_FILE = PROFILE_DIR / "settings.json"
DISCORD_WEBHOOK_FILE = PROFILE_DIR / "discord_webhook.txt"
LOG_FILE = LOG_DIR / "aggregator.log"

# ---------------------------------------------------------------------------
# Collecte (JobSpy) — valeurs par défaut
# ---------------------------------------------------------------------------
# Sites interrogés. Valeurs possibles : linkedin, indeed, glassdoor,
# zip_recruiter, google (non fonctionnel actuellement), bayt, naukri,
# bdjobs, hellowork, seek, plus les sources wttj, profilculture, afjv, apec,
# jooble et artstation (voir custom_sources.py).
SITES = [
    "linkedin",
    "indeed",
    "glassdoor",
    "hellowork",
    "wttj",
    "profilculture",
    "afjv",
    "apec",
    "jooble",
    "artstation",
]

# Sources hors JobSpy (France et international), dans custom_sources.py.
CUSTOM_SITES = [
    "wttj",
    "profilculture",
    "afjv",
    "apec",
    "jooble",
    "artstation",
]

# Un terme = une recherche lancée sur chaque site. Valeurs de repli, alignées
# sur le profil d'exemple livré (profile_templates/exemple).
SEARCH_TERMS = [
    "Boulanger",
    "Boulangerie",
    "Ouvrier boulanger",
    "Responsable de fournil",
]

LOCATION = "France"
# Pays interrogé par Indeed (et Glassdoor) : JobSpy choisit le site national
# (france -> fr.indeed.com) et les en-têtes associés. La zone réellement
# cherchée reste LOCATION ; cette valeur ne filtre pas les résultats.
# Valeur canonique (nom officiel JobSpy, en minuscules). C'est le seul champ
# géographique de l'interface : son libellé sert aussi de localisation
# (voir indeed_country_label).
COUNTRY_INDEED = "france"
DISTANCE_KM = 50

# Bornes acceptées pour la distance (interface web ET settings.json).
# 2 000 km couvre toute la France métropolitaine depuis n'importe quelle
# ville de référence (le maximum utile y est d'environ 1 200 km).
DISTANCE_KM_MIN = 0
DISTANCE_KM_MAX = 2000

# Ville de référence pour le filtre de distance (calcul depuis cette ville).
# Les offres en télétravail complet ne sont pas concernées par la distance.
REFERENCE_CITY = "Paris"

# Les offres hybrides/partielles restent soumises à la distance.
# Passe à True pour les traiter comme du télétravail complet.
DISTANCE_IGNORE_HYBRID = False

# Zones géographiques que l'utilisateur peut exclure en plus du rayon de
# distance. Valeurs autorisées : "dom_tom", "metropole", "corse",
# "international". La Corse est volontairement une zone distincte de la
# métropole : les exclusions ne peuvent pas être toutes cumulées (maximum 3).
GEO_EXCLUSIONS: list[str] = []
GEO_EXCLUSIONS_MAX = 3
GEO_EXCLUSIONS_VALUES = ("dom_tom", "metropole", "corse", "international")

# Recherche internationale : les exclusions DOM-TOM / métropole / Corse ne
# s'appliquent pas hors de France.
INTERNATIONAL = False

# Nombre maximum d'offres demandées à CHAQUE site pour CHAQUE recherche.
# C'est une limite technique des sites, réglable dans l'interface.
RESULTS_WANTED = 30

# Pause entre deux requêtes (site/terme) pour limiter les erreurs 429.
SEARCH_DELAY_SECONDS = 3.0

# LinkedIn : plafond de résultats demandés par terme (0 = pas de plafond).
# JobSpy interroge LinkedIn page par page (10 résultats par page) : demander
# 10 évite la requête de page 2, qui déclenche une partie des 429.
LINKEDIN_RESULTS_WANTED = 10

# Cadence : ordre aléatoire des sites et des termes à chaque passage (on ne
# commence plus systématiquement par LinkedIn) et variation du délai entre
# deux requêtes. Une pause supplémentaire précède chaque recherche LinkedIn
# pour éviter les rafales.
RANDOMIZE_QUERY_ORDER = True
SEARCH_DELAY_JITTER = 0.4
LINKEDIN_EXTRA_DELAY_MIN = 4.0
LINKEDIN_EXTRA_DELAY_MAX = 12.0

# Attente maximale (secondes) d'une collecte si une autre tourne déjà : les
# passages s'enchaînent au lieu de se chevaucher. 0 = ignorer le passage.
COLLECT_LOCK_WAIT_SECONDS = 900

# Ne garder que les offres publiées il y a moins de X heures (168 h = 7 jours).
HOURS_OLD = 168

# Sites pour lesquels on télécharge la description complète. C'est toujours
# activé : les descriptions sont nécessaires au scoring et aux notifications
# Discord (le programme tourne en tâche de fond, la durée importe peu).
# LinkedIn n'est pas inclus ici : JobSpy reçoit souvent des 429 sur les
# pages de détail. Les offres LinkedIn retenues passent par un fallback
# direct après filtrage (collector.enrich_missing_descriptions).
FETCH_DESCRIPTIONS_SITES = [
    "indeed",
    "glassdoor",
    "hellowork",
    "wttj",
    "profilculture",
    "afjv",
    "apec",
    "artstation",
]

# ---------------------------------------------------------------------------
# Sources hors JobSpy
# ---------------------------------------------------------------------------
# Welcome to the Jungle : index Algolia public utilisé par le site.
# Ces valeurs sont publiques (visibles dans le JS du site) et peuvent changer.
WTTJ_ALGOLIA_APP_ID = "CSEKHVMS53"
WTTJ_ALGOLIA_API_KEY = "4bd8f6215d0cc52b26430765769e65a0"
WTTJ_ALGOLIA_INDEX = "wttj_jobs_production_fr"
WTTJ_FILTER_COUNTRY = "offices.country_code:FR"

# AFJV : flux RSS récent + page métier (infographie 2D/3D).
AFJV_RSS_URL = "https://emploi.afjv.com/rss.xml"
AFJV_LIST_URL = "https://emploi.afjv.com/metier/infographiste-2d-3d"

# Profil Culture : nombre maximum de pages de liste parcourues par collecte.
# La pagination s'arrête aussi dès que les offres sont plus anciennes que
# HOURS_OLD (la liste est triée par date décroissante).
PROFILCULTURE_MAX_PAGES = 10

# APEC : API JSON du site, protégée par DataDome. Le cookie est lié à
# l'empreinte du navigateur et de l'IP : le rejouer depuis requests/curl_cffi
# est refusé (403) même avec le bon User-Agent. On utilise donc par défaut un
# vrai navigateur piloté par Playwright (Edge, Chrome, Opera, Chromium ou
# Firefox : browser_choice.py choisit le premier disponible), fenêtre masquée
# (le mode headless est détecté et bloqué). Le profil persistant conserve le
# cookie DataDome entre les collectes.
# Le cookie manuel ci-dessous sert au mode HTTP de secours.
APEC_API_URL = "https://www.apec.fr/cms/webservices/rechercheOffre"
APEC_USE_BROWSER = True
APEC_BROWSER_PROFILE = DATA_DIR / "apec_browser_profile"
# "auto" = navigateur par défaut de Windows (celui qui ouvre l'interface) en
# priorité, puis Edge, Chrome, Opera, Chromium puis Firefox (premier installé).
# Forçable : "msedge", "chrome", "opera", "chromium" ou "firefox" ; la variable
# d'environnement APEC_BROWSER_CHANNEL est prioritaire.
APEC_BROWSER_CHANNEL = "auto"
# DataDome bloque le navigateur headless : laisser False.
APEC_BROWSER_HEADLESS = False
# Collecte silencieuse : la fenêtre du navigateur est masquée (le navigateur
# reste « headful », donc non détecté comme headless). Mettre False, ou définir
# APEC_BROWSER_SILENT=0, pour voir la fenêtre (utile pour valider un captcha
# DataDome).
APEC_BROWSER_SILENT = True
APEC_BROWSER_TIMEOUT = 60
APEC_COOKIE = ""
# User-Agent exact du navigateur qui a fourni le cookie. DataDome associe le
# cookie à l'empreinte du navigateur : si APEC refuse un cookie pourtant
# valide, collez ici le User-Agent de la requête (DevTools → Réseau).
# Vide = User-Agent Chrome par défaut (custom_sources.py). Peut aussi être
# défini par la variable d'environnement APEC_USER_AGENT.
APEC_USER_AGENT = ""

# Jooble : le site France est protégé par Cloudflare ; l'API officielle exige
# une clé par pays. Pour éviter cette configuration, on utilise un vrai
# navigateur silencieux (fenêtre masquée, choisie par browser_choice.py) et on
# lit les cartes de résultats. Le profil persistant conserve la validation
# Cloudflare. La recherche utilise REFERENCE_CITY comme lieu.
JOOBLE_BASE_URL = "https://fr.jooble.org"
JOOBLE_BROWSER_PROFILE = DATA_DIR / "jooble_browser_profile"
# "auto" = navigateur par défaut de Windows, puis Edge, Chrome, Opera,
# Chromium puis Firefox (premier installé) ;
# surchargeable par la variable d'environnement JOOBLE_BROWSER_CHANNEL.
JOOBLE_BROWSER_CHANNEL = "auto"
# Cloudflare bloque le navigateur headless : laisser False.
JOOBLE_BROWSER_HEADLESS = False
# Collecte silencieuse : fenêtre du navigateur masquée. Mettre False, ou
# définir JOOBLE_BROWSER_SILENT=0, pour voir la fenêtre (vérification
# Cloudflare par exemple).
JOOBLE_BROWSER_SILENT = True
JOOBLE_BROWSER_TIMEOUT = 60

# ArtStation Jobs : API publique du site.
ARTSTATION_JOBS_URL = "https://www.artstation.com/api/v2/jobs/public/jobs.json"
ARTSTATION_JOBS_REFERER = "https://www.artstation.com/jobs"

# "markdown" = mise en forme conservée, "plain" = texte brut.
DESCRIPTION_FORMAT = "markdown"

# Proxys optionnels, utiles si un site bloque les requêtes.
PROXIES: list[str] = []

# 0 = erreurs seulement, 1 = erreurs + avertissements, 2 = tout.
VERBOSE_JOBSPY = 1

# ---------------------------------------------------------------------------
# Discord — valeurs par défaut
# ---------------------------------------------------------------------------
# Le webhook n'est jamais écrit dans le code :
#   1. variable d'environnement DISCORD_WEBHOOK_URL (prioritaire),
#   2. sinon fichier discord_webhook.txt DANS LE DOSSIER DU PROFIL.
DISCORD_MIN_SCORE = 30

# Pause entre deux messages Discord (secondes).
DISCORD_DELAY_SECONDS = 2.0

# Longueur maximale de l'extrait de description envoyé sur Discord.
DISCORD_DESCRIPTION_MAX_CHARS = 800

# ---------------------------------------------------------------------------
# Valeurs par défaut mémorisées (pour pouvoir réappliquer un profil)
# ---------------------------------------------------------------------------
_DEFAULTS = {
    "SITES": list(SITES),
    "SEARCH_TERMS": list(SEARCH_TERMS),
    "LOCATION": LOCATION,
    "COUNTRY_INDEED": COUNTRY_INDEED,
    "DISTANCE_KM": DISTANCE_KM,
    "REFERENCE_CITY": REFERENCE_CITY,
    "DISTANCE_IGNORE_HYBRID": DISTANCE_IGNORE_HYBRID,
    "GEO_EXCLUSIONS": list(GEO_EXCLUSIONS),
    "INTERNATIONAL": INTERNATIONAL,
    "RESULTS_WANTED": RESULTS_WANTED,
    "SEARCH_DELAY_SECONDS": SEARCH_DELAY_SECONDS,
    "HOURS_OLD": HOURS_OLD,
    "DESCRIPTION_FORMAT": DESCRIPTION_FORMAT,
    "PROXIES": list(PROXIES),
    "VERBOSE_JOBSPY": VERBOSE_JOBSPY,
    "DISCORD_MIN_SCORE": DISCORD_MIN_SCORE,
    "DISCORD_DELAY_SECONDS": DISCORD_DELAY_SECONDS,
    "DISCORD_DESCRIPTION_MAX_CHARS": DISCORD_DESCRIPTION_MAX_CHARS,
}


# ---------------------------------------------------------------------------
# Pays pour Indeed (valeurs acceptées par JobSpy)
# ---------------------------------------------------------------------------
# JobSpy valide ce champ contre son enum Country : le nom doit être l'un des
# 62 pays qu'il connaît (france, belgium, switzerland, uk, usa, germany...).
# Une valeur inconnue fait échouer la source Indeed pour le passage.
# Quelques équivalents français sont acceptés pour éviter les pièges.
INDEED_COUNTRY_ALIASES = {
    "allemagne": "germany",
    "angleterre": "uk",
    "autriche": "austria",
    "belgique": "belgium",
    "espagne": "spain",
    "etats unis": "usa",
    "grece": "greece",
    "irlande": "ireland",
    "italie": "italy",
    "maroc": "morocco",
    "pays bas": "netherlands",
    "pologne": "poland",
    "portugal": "portugal",
    "royaume uni": "uk",
    "suisse": "switzerland",
}


# Noms français des pays : reconnaissance d'un pays dans la localisation
# (indeed_country_for_location) et liste renvoyée par /api/countries.
INDEED_COUNTRY_LABELS = {
    "argentina": "Argentine",
    "australia": "Australie",
    "austria": "Autriche",
    "bahrain": "Bahreïn",
    "belgium": "Belgique",
    "brazil": "Brésil",
    "canada": "Canada",
    "chile": "Chili",
    "china": "Chine",
    "colombia": "Colombie",
    "costa rica": "Costa Rica",
    "czech republic": "Tchéquie",
    "denmark": "Danemark",
    "ecuador": "Équateur",
    "egypt": "Égypte",
    "finland": "Finlande",
    "france": "France",
    "germany": "Allemagne",
    "greece": "Grèce",
    "hong kong": "Hong Kong",
    "hungary": "Hongrie",
    "india": "Inde",
    "indonesia": "Indonésie",
    "ireland": "Irlande",
    "israel": "Israël",
    "italy": "Italie",
    "japan": "Japon",
    "kuwait": "Koweït",
    "luxembourg": "Luxembourg",
    "malaysia": "Malaisie",
    "mexico": "Mexique",
    "morocco": "Maroc",
    "netherlands": "Pays-Bas",
    "new zealand": "Nouvelle-Zélande",
    "nigeria": "Nigeria",
    "norway": "Norvège",
    "oman": "Oman",
    "pakistan": "Pakistan",
    "panama": "Panama",
    "peru": "Pérou",
    "philippines": "Philippines",
    "poland": "Pologne",
    "portugal": "Portugal",
    "qatar": "Qatar",
    "romania": "Roumanie",
    "saudi arabia": "Arabie saoudite",
    "singapore": "Singapour",
    "south africa": "Afrique du Sud",
    "south korea": "Corée du Sud",
    "spain": "Espagne",
    "sweden": "Suède",
    "switzerland": "Suisse",
    "taiwan": "Taïwan",
    "thailand": "Thaïlande",
    "türkiye": "Turquie",
    "uk": "Royaume-Uni",
    "ukraine": "Ukraine",
    "united arab emirates": "Émirats arabes unis",
    "uruguay": "Uruguay",
    "usa": "États-Unis",
    "venezuela": "Venezuela",
    "vietnam": "Vietnam",
}


def _country_key(value: object) -> str:
    """Clé de comparaison d'un pays (minuscules, sans accents ni ponctuation)."""
    text = str(value or "").strip()
    if not text:
        return ""
    key = unicodedata.normalize("NFKD", text)
    key = key.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", " ", key).strip()


def normalize_indeed_country(value: object) -> str:
    """Nom de pays canonique (valeur acceptée par JobSpy), ou chaîne vide.

    « France » et « france » donnent tous deux « france », « Belgique »
    donne « belgium ».
    """
    from jobspy.model import Country  # import local : config reste léger

    key = _country_key(value)
    if not key:
        return ""
    candidate = INDEED_COUNTRY_ALIASES.get(key, key)
    try:
        return Country(candidate).value
    except ValueError:
        return ""


def indeed_country_options() -> list[dict[str, str]]:
    """Pays proposés dans le menu déroulant (liste triée par libellé).

    La liste vient de l'enum Country de JobSpy : elle reste alignée sur la
    version installée.
    """
    from jobspy.model import Country

    options = [
        {
            "value": country.value,
            "label": INDEED_COUNTRY_LABELS.get(country.value, country.value.title()),
        }
        for country in Country
    ]
    return sorted(options, key=lambda option: _country_key(option["label"]))


def indeed_country_label(value: object) -> str:
    """Libellé français d'un pays JobSpy (« france » -> « France »).

    L'interface n'a plus qu'un menu de pays : le libellé choisi sert de
    localisation pour toutes les sources. Une valeur inconnue donne « ».
    """
    canonical = normalize_indeed_country(value)
    if not canonical:
        return ""
    return INDEED_COUNTRY_LABELS.get(canonical, canonical.title())


def indeed_country_for_location(value: object) -> str:
    """Pays JobSpy déduit d'une localisation (« france » par défaut).

    Le pays n'est pas demandé par l'interface : « Allemagne » donne « germany »,
    « Paris » ou « Île-de-France » donnent « france ». Quand la localisation
    noie le pays dans une adresse (« Paris, Belgique », « Berlin, Allemagne »),
    le nom du pays est cherché mot à mot, du plus long au plus court.
    """
    text = _country_key(value)
    if not text:
        return _DEFAULTS["COUNTRY_INDEED"]
    direct = normalize_indeed_country(text)
    if direct:
        return direct
    padded = f" {text} "
    candidates = sorted(
        (
            (_country_key(option["label"]), option["value"])
            for option in indeed_country_options()
        ),
        key=lambda item: len(item[0]),
        reverse=True,
    )
    for needle, country in candidates:
        if needle and f" {needle} " in padded:
            return country
    return _DEFAULTS["COUNTRY_INDEED"]


# ---------------------------------------------------------------------------
# Profils et surcharges (data/profiles/<profil>/settings.json)
# ---------------------------------------------------------------------------
def _set_paths(profile: str) -> None:
    """Met à jour les chemins pour un profil donné."""
    global PROFILE_NAME, PROFILE_DIR
    global JOBS_RAW_CSV, JOBS_DEDUPED_CSV, JOBS_FILTERED_CSV, JOBS_SEEN_JSON
    global SETTINGS_FILE, DISCORD_WEBHOOK_FILE

    PROFILE_NAME = profile
    PROFILE_DIR = PROFILES_DIR / profile
    JOBS_RAW_CSV = PROFILE_DIR / "jobs_raw.csv"
    JOBS_DEDUPED_CSV = PROFILE_DIR / "jobs_deduped.csv"
    JOBS_FILTERED_CSV = PROFILE_DIR / "jobs_filtered.csv"
    JOBS_SEEN_JSON = PROFILE_DIR / "jobs_seen.json"
    SETTINGS_FILE = PROFILE_DIR / "settings.json"
    DISCORD_WEBHOOK_FILE = PROFILE_DIR / "discord_webhook.txt"


def load_settings(path: Path | None = None) -> dict:
    """Lit le settings.json du profil actif s'il existe (dict vide sinon)."""
    path = path or SETTINGS_FILE
    if not path.exists():
        return {}

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

    return data if isinstance(data, dict) else {}


def _as_int(value: object, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _as_float(value: object, default: float, minimum: float, maximum: float) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _as_str_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _as_geo_exclusions(value: object) -> list[str]:
    """Liste bornée des zones géographiques à exclure.

    Les doublons et valeurs inconnues sont ignorés. La liste est limitée à
    GEO_EXCLUSIONS_MAX zones.
    """
    if not isinstance(value, list):
        return []
    selected: list[str] = []
    for item in value:
        key = str(item).strip().lower()
        if key not in GEO_EXCLUSIONS_VALUES or key in selected:
            continue
        selected.append(key)
        if len(selected) >= GEO_EXCLUSIONS_MAX:
            break
    return selected


def _as_dict(value: object) -> dict:
    """Sous-section du settings.json (dict vide si absente ou invalide)."""
    return value if isinstance(value, dict) else {}


def _apply_overrides() -> None:
    """Réinitialise les valeurs par défaut puis applique le settings.json."""
    global SITES, SEARCH_TERMS, LOCATION, COUNTRY_INDEED, DISTANCE_KM
    global REFERENCE_CITY, DISTANCE_IGNORE_HYBRID, GEO_EXCLUSIONS
    global INTERNATIONAL
    global RESULTS_WANTED, SEARCH_DELAY_SECONDS, HOURS_OLD
    global DESCRIPTION_FORMAT
    global PROXIES, VERBOSE_JOBSPY
    global DISCORD_MIN_SCORE, DISCORD_DELAY_SECONDS
    global DISCORD_DESCRIPTION_MAX_CHARS

    SITES = list(_DEFAULTS["SITES"])
    SEARCH_TERMS = list(_DEFAULTS["SEARCH_TERMS"])
    LOCATION = _DEFAULTS["LOCATION"]
    COUNTRY_INDEED = _DEFAULTS["COUNTRY_INDEED"]
    DISTANCE_KM = _DEFAULTS["DISTANCE_KM"]
    REFERENCE_CITY = _DEFAULTS["REFERENCE_CITY"]
    DISTANCE_IGNORE_HYBRID = _DEFAULTS["DISTANCE_IGNORE_HYBRID"]
    GEO_EXCLUSIONS = list(_DEFAULTS["GEO_EXCLUSIONS"])
    INTERNATIONAL = _DEFAULTS["INTERNATIONAL"]
    RESULTS_WANTED = _DEFAULTS["RESULTS_WANTED"]
    SEARCH_DELAY_SECONDS = _DEFAULTS["SEARCH_DELAY_SECONDS"]
    HOURS_OLD = _DEFAULTS["HOURS_OLD"]
    DESCRIPTION_FORMAT = _DEFAULTS["DESCRIPTION_FORMAT"]
    PROXIES = list(_DEFAULTS["PROXIES"])
    VERBOSE_JOBSPY = _DEFAULTS["VERBOSE_JOBSPY"]
    DISCORD_MIN_SCORE = _DEFAULTS["DISCORD_MIN_SCORE"]
    DISCORD_DELAY_SECONDS = _DEFAULTS["DISCORD_DELAY_SECONDS"]
    DISCORD_DESCRIPTION_MAX_CHARS = _DEFAULTS["DISCORD_DESCRIPTION_MAX_CHARS"]

    settings = load_settings()
    search = _as_dict(settings.get("search"))
    discord = _as_dict(settings.get("discord"))

    SITES = _as_str_list(search.get("sites")) or SITES
    if "search_terms" in search:
        # Une liste vide est volontaire (profil neuf) : ne pas remettre les
        # termes d'exemple à la place.
        SEARCH_TERMS = _as_str_list(search.get("search_terms"))
    else:
        SEARCH_TERMS = list(_DEFAULTS["SEARCH_TERMS"])

    location = search.get("location")
    if isinstance(location, str) and location.strip():
        LOCATION = location.strip()

    country = str(search.get("country_indeed") or "").strip()
    if country:
        # Valeur canonique (menu déroulant dans l'interface) ; une valeur
        # inconnue est conservée telle quelle pour que JobSpy la signale.
        COUNTRY_INDEED = normalize_indeed_country(country) or country

    DISTANCE_KM = _as_int(
        search.get("distance_km"), DISTANCE_KM, DISTANCE_KM_MIN, DISTANCE_KM_MAX
    )

    reference_city = search.get("reference_city")
    if isinstance(reference_city, str) and reference_city.strip():
        REFERENCE_CITY = reference_city.strip()

    ignore_hybrid = search.get("distance_ignore_hybrid")
    if isinstance(ignore_hybrid, bool):
        DISTANCE_IGNORE_HYBRID = ignore_hybrid

    GEO_EXCLUSIONS = _as_geo_exclusions(search.get("geo_exclusions"))

    international = search.get("international")
    if isinstance(international, bool):
        INTERNATIONAL = international

    RESULTS_WANTED = _as_int(search.get("results_wanted"), RESULTS_WANTED, 1, 100)
    SEARCH_DELAY_SECONDS = _as_float(
        search.get("search_delay_seconds"), SEARCH_DELAY_SECONDS, 0.0, 60.0
    )
    HOURS_OLD = _as_int(search.get("hours_old"), HOURS_OLD, 1, 720)

    description_format = search.get("description_format")
    if description_format in ("markdown", "plain"):
        DESCRIPTION_FORMAT = str(description_format)

    proxies = search.get("proxies")
    if isinstance(proxies, list):
        PROXIES = _as_str_list(proxies)

    VERBOSE_JOBSPY = _as_int(search.get("verbose_jobspy"), VERBOSE_JOBSPY, 0, 2)

    DISCORD_MIN_SCORE = _as_int(discord.get("min_score"), DISCORD_MIN_SCORE, 0, 500)
    DISCORD_DELAY_SECONDS = _as_float(
        discord.get("delay_seconds"), DISCORD_DELAY_SECONDS, 0.0, 60.0
    )
    DISCORD_DESCRIPTION_MAX_CHARS = _as_int(
        discord.get("description_max_chars"), DISCORD_DESCRIPTION_MAX_CHARS, 200, 3500
    )


def set_profile(profile: str) -> None:
    """Change le profil actif : chemins puis réglages du profil."""
    name = str(profile or DEFAULT_PROFILE).strip().lower()
    if not name or name in {".", ".."} or "/" in name or "\\" in name:
        name = DEFAULT_PROFILE

    _set_paths(name)
    _apply_overrides()


set_profile(os.environ.get("JOBSPY_PROFILE", DEFAULT_PROFILE))

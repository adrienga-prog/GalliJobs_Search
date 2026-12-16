"""filters.py — Étape 3 : filtrage des offres.

But : ne garder que les offres qui correspondent au profil (métier, type de
contrat, durée, télétravail) et écarter le reste.

Règles, dans l'ordre :
    1. le TITRE (ou l'entreprise) contient un mot-clé interdit -> rejet ;
    2. la DESCRIPTION contient un mot-clé interdit               -> rejet ;
    3. le type de contrat détecté n'est pas accepté              -> rejet
       (CDI, CDD, freelance, stage, intérim, alternance) ;
    4. la durée détectée n'est pas acceptée                      -> rejet
       (temps plein, temps partiel) ;
    5. le mode de télétravail détecté n'est pas accepté          -> rejet
       (aucun, partiel, complet) ;
    6. le TITRE contient un mot-clé métier                       -> conservé ;
    7. sinon, la DESCRIPTION contient au moins N mots-clés métier -> conservé ;
    8. sinon                                                     -> rejeté.

Les critères 3 à 5 sont **fail-open** : quand une offre ne permet pas de
savoir (aucune mention, type inconnu), elle est conservée. Ils ne servent
qu'à écarter ce qui est explicitement hors critères.

Si aucune liste de mots-clés métier n'est renseignée, le filtre métier est
désactivé : l'outil reste généraliste (les critères contrat / durée /
télétravail suffisent). L'option `filter_with_search_terms` (activée par
défaut) ajoute les termes de recherche aux mots-clés autorisés : l'utilisateur
n'a pas à recopier les mêmes termes. Décochée, seules les listes explicites
filtrent.

On ne rejette jamais sur la seule description : une offre dont le titre est
reconnu doit rester, même si sa description parle d'autre chose.

Les comparaisons sont accent-insensibles grâce à normalize_text()
de dedup.py. Les mots-clés sont normalisés à la lecture des réglages et
comparés en respectant les limites de mots : "3d" ne correspond pas à
"3DEXPERIENCE".

Appelé par main.py après dedup.py.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Sequence

import pandas as pd

import config
from dedup import normalize_text

logger = logging.getLogger(__name__)

# Nombre de mots-clés spécifiques exigés dans la description quand le
# titre ne contient rien de reconnaissable.
DEFAULT_MIN_DESCRIPTION_HITS = 2

# Mots-clés cherchés dans le TITRE. Vide par défaut : l'outil est
# généraliste, chaque profil renseigne son métier dans l'interface.
DEFAULT_TITLE_KEYWORDS: list[str] = []

# Mots-clés cherchés dans la DESCRIPTION (vide par défaut).
DEFAULT_DESCRIPTION_KEYWORDS: list[str] = []

# Mots-clés interdits, cherchés dans le TITRE uniquement (vide par défaut).
DEFAULT_TITLE_REJECT_KEYWORDS: list[str] = []

# Mots-clés interdits, cherchés dans la DESCRIPTION (vide par défaut).
DEFAULT_DESCRIPTION_REJECT_KEYWORDS: list[str] = []

# Les termes de recherche servent aussi de mots-clés autorisés par défaut :
# l'utilisateur n'a pas à les recopier dans la liste des mots-clés.
DEFAULT_FILTER_WITH_SEARCH_TERMS = True

# ---------------------------------------------------------------------------
# Type de contrat accepté, durée du travail, télétravail
# ---------------------------------------------------------------------------
# Valeurs utilisées dans settings.json (bloc `filters`) et dans l'interface.
# Les annotations explicites évitent l'inférence en tuple de `Literal`, qui
# rendrait les listes dérivées incompatibles avec `Sequence[str]`.
CONTRACT_TYPES: tuple[str, ...] = (
    "cdi",
    "cdd",
    "freelance",
    "stage",
    "interim",
    "alternance",
)
WORK_DURATIONS: tuple[str, ...] = ("fulltime", "parttime")
REMOTE_MODES: tuple[str, ...] = ("none", "partial", "full")

# Par défaut, tout est accepté : l'outil est généraliste.
DEFAULT_CONTRACT_TYPES: list[str] = list(CONTRACT_TYPES)
DEFAULT_WORK_DURATIONS: list[str] = list(WORK_DURATIONS)
DEFAULT_REMOTE_MODES: list[str] = list(REMOTE_MODES)

# Mentions explicites d'un contrat. On regarde d'abord le TITRE, puis la
# description, et la première famille trouvée l'emporte (du plus spécifique
# au plus général : « stage » avant « cdd », etc.).
CONTRACT_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("stage", ("stage", "stagiaire", "internship", "intern")),
    (
        "alternance",
        (
            "alternance",
            "alternant",
            "contrat d apprentissage",
            "contrat de professionnalisation",
        ),
    ),
    ("interim", ("interim", "interimaire", "temporary", "travail temporaire")),
    ("freelance", ("freelance", "independant", "auto entrepreneur")),
    ("cdd", ("cdd", "contrat a duree determinee", "saisonnier", "contract")),
    ("cdi", ("cdi", "contrat a duree indeterminee", "permanent")),
)

# Type fourni par la plateforme quand le texte ne permet pas de le déduire.
JOB_TYPE_CONTRACT = {
    "internship": "stage",
    "intern": "stage",
    "temporary": "interim",
    "contract": "cdd",
    "freelance": "freelance",
    "fulltime": "cdi",
}
JOB_TYPE_DURATION = {"fulltime": "fulltime", "parttime": "parttime"}

FULLTIME_KEYWORDS = ("temps plein", "temps complet", "full time", "35 heures")
PARTTIME_KEYWORDS = ("temps partiel", "part time", "mi temps", "temps partage")

FULL_REMOTE_KEYWORDS = (
    "100 teletravail",
    "teletravail complet",
    "teletravail total",
    "teletravail integral",
    "full remote",
    "remote total",
    "travail a distance",
)
PARTIAL_REMOTE_KEYWORDS = (
    "hybride",
    "hybrid",
    "teletravail partiel",
    "teletravail occasionnel",
    "remote partiel",
    "jours de teletravail",
)
NO_REMOTE_KEYWORDS = (
    "pas de teletravail",
    "aucun teletravail",
    "100 presentiel",
    "presentiel uniquement",
)


# ---------------------------------------------------------------------------
# Surcharges via l'interface web / le profil actif (settings.json)
# ---------------------------------------------------------------------------
TITLE_KEYWORDS = list(DEFAULT_TITLE_KEYWORDS)
DESCRIPTION_KEYWORDS = list(DEFAULT_DESCRIPTION_KEYWORDS)
TITLE_REJECT_KEYWORDS = list(DEFAULT_TITLE_REJECT_KEYWORDS)
DESCRIPTION_REJECT_KEYWORDS = list(DEFAULT_DESCRIPTION_REJECT_KEYWORDS)
MIN_DESCRIPTION_HITS = DEFAULT_MIN_DESCRIPTION_HITS
FILTER_WITH_SEARCH_TERMS = DEFAULT_FILTER_WITH_SEARCH_TERMS
ALLOWED_CONTRACT_TYPES: list[str] = list(DEFAULT_CONTRACT_TYPES)
ALLOWED_WORK_DURATIONS: list[str] = list(DEFAULT_WORK_DURATIONS)
ALLOWED_REMOTE_MODES: list[str] = list(DEFAULT_REMOTE_MODES)


def _keywords(
    settings: dict, key: str, default: list[str], allow_empty: bool = False
) -> list[str]:
    """Liste de mots-clés surchargée et renormalisée."""
    if key not in settings:
        return list(default)

    values = settings.get(key)
    if not isinstance(values, list):
        return list(default)

    cleaned = [normalize_text(value) for value in values]
    cleaned = [value for value in cleaned if value]
    if not cleaned and not allow_empty:
        return list(default)
    return list(dict.fromkeys(cleaned))


def _selection(
    settings: dict,
    key: str,
    allowed: Sequence[str],
    fallback: Sequence[str],
) -> list[str]:
    """Sous-ensemble validé d'une liste de critères (contrat, durée, télétravail).

    Une liste présente mais vide signifie « tout accepter » : le filtre
    correspondant est alors désactivé.
    """
    values = settings.get(key)
    if not isinstance(values, list):
        return list(fallback)
    cleaned = [
        str(value).strip().lower() for value in values if str(value).strip()
    ]
    return [value for value in cleaned if value in allowed]


def _boolean(settings: dict, key: str, default: bool) -> bool:
    """Valeur booléenne du bloc de réglages (valeur par défaut sinon)."""
    value = settings.get(key)
    return value if isinstance(value, bool) else default


def reload_settings() -> None:
    """Recharge les filtres du profil actif (main.py / filter_jobs)."""
    global TITLE_KEYWORDS, DESCRIPTION_KEYWORDS, TITLE_REJECT_KEYWORDS
    global DESCRIPTION_REJECT_KEYWORDS
    global MIN_DESCRIPTION_HITS, FILTER_WITH_SEARCH_TERMS
    global ALLOWED_CONTRACT_TYPES, ALLOWED_WORK_DURATIONS, ALLOWED_REMOTE_MODES

    settings = config.load_settings()
    block = settings.get("filters")
    if not isinstance(block, dict):
        block = {}

    TITLE_KEYWORDS = _keywords(
        block, "title_keywords", DEFAULT_TITLE_KEYWORDS, allow_empty=True
    )
    DESCRIPTION_KEYWORDS = _keywords(
        block,
        "description_keywords",
        DEFAULT_DESCRIPTION_KEYWORDS,
        allow_empty=True,
    )
    FILTER_WITH_SEARCH_TERMS = _boolean(
        block, "filter_with_search_terms", DEFAULT_FILTER_WITH_SEARCH_TERMS
    )
    if FILTER_WITH_SEARCH_TERMS:
        search_block = settings.get("search")
        raw_terms = (
            search_block.get("search_terms")
            if isinstance(search_block, dict)
            else None
        )
        if not isinstance(raw_terms, list):
            raw_terms = config.SEARCH_TERMS
        search_keywords = [
            normalize_text(str(term)) for term in raw_terms if str(term).strip()
        ]
        search_keywords = list(
            dict.fromkeys(term for term in search_keywords if term)
        )
        if search_keywords:
            TITLE_KEYWORDS = list(dict.fromkeys(TITLE_KEYWORDS + search_keywords))
            DESCRIPTION_KEYWORDS = list(
                dict.fromkeys(DESCRIPTION_KEYWORDS + search_keywords)
            )
    TITLE_REJECT_KEYWORDS = _keywords(
        block,
        "reject_keywords",
        DEFAULT_TITLE_REJECT_KEYWORDS,
        allow_empty=True,
    )
    DESCRIPTION_REJECT_KEYWORDS = _keywords(
        block,
        "description_reject_keywords",
        DEFAULT_DESCRIPTION_REJECT_KEYWORDS,
        allow_empty=True,
    )

    try:
        MIN_DESCRIPTION_HITS = int(
            block.get("min_description_hits", DEFAULT_MIN_DESCRIPTION_HITS)
        )
    except (TypeError, ValueError):
        MIN_DESCRIPTION_HITS = DEFAULT_MIN_DESCRIPTION_HITS
    MIN_DESCRIPTION_HITS = max(1, min(10, MIN_DESCRIPTION_HITS))

    ALLOWED_CONTRACT_TYPES = _selection(
        block,
        "contract_types",
        CONTRACT_TYPES,
        DEFAULT_CONTRACT_TYPES,
    )
    ALLOWED_WORK_DURATIONS = _selection(
        block,
        "work_durations",
        WORK_DURATIONS,
        DEFAULT_WORK_DURATIONS,
    )
    ALLOWED_REMOTE_MODES = _selection(
        block,
        "remote_modes",
        REMOTE_MODES,
        DEFAULT_REMOTE_MODES,
    )


reload_settings()


def find_keywords_word(text: str, keywords: list[str]) -> list[str]:
    """Renvoie les mots-clés présents dans un texte normalisé.

    La recherche respecte les limites de mots : « intern » ne correspond pas
    à « international » et « 3d » ne correspond pas à « 3DEXPERIENCE ». Un
    « s » final optionnel accepte les pluriels (« environment artists »,
    « games ») et permet à « 3d » de correspondre à « 3ds ».
    """
    return [
        keyword
        for keyword in keywords
        if re.search(rf"\b{re.escape(keyword)}s?\b", text)
    ]


def job_types_of(row: pd.Series) -> list[str]:
    """Types d'offre d'une annonce ('fulltime, contract' -> ['fulltime', ...])."""
    raw = row.get("job_type")
    if not isinstance(raw, str) or not raw.strip():
        return []
    return [
        part.strip().lower()
        for part in raw.replace("/", ",").split(",")
        if part.strip()
    ]


def _contract_families(text: str) -> list[str]:
    """Familles de contrats explicitement citées dans un texte normalisé."""
    return [
        contract
        for contract, keywords in CONTRACT_KEYWORDS
        if find_keywords_word(text, list(keywords))
    ]


def contract_types_of(row: pd.Series) -> set[str]:
    """Types de contrat détectés pour une offre (vide si indéterminable).

    Le titre est prioritaire : s'il cite un ou plusieurs contrats, ce sont
    eux. Sinon la description décide, mais seulement quand elle ne cite
    qu'un seul contrat : une annonce qui liste « CDI, CDD, alternance... »
    (agence d'intérim, annonce vitrine) reste indéterminée, donc conservée.
    Source finale : le type fourni par la plateforme (valeurs JobSpy).
    """
    title_families = _contract_families(normalize_text(row.get("title")))
    if title_families:
        return set(title_families)

    description_families = _contract_families(normalize_text(row.get("description")))
    if len(description_families) == 1:
        return {description_families[0]}
    if description_families:
        return set()

    return {
        JOB_TYPE_CONTRACT[value]
        for value in job_types_of(row)
        if value in JOB_TYPE_CONTRACT
    }


def work_duration_of(row: pd.Series) -> str:
    """Durée détectée : "fulltime", "parttime" ou "" (inconnue)."""
    for text in (
        normalize_text(row.get("title")),
        normalize_text(row.get("description")),
    ):
        if find_keywords_word(text, list(PARTTIME_KEYWORDS)):
            return "parttime"
        if find_keywords_word(text, list(FULLTIME_KEYWORDS)):
            return "fulltime"
    for value in job_types_of(row):
        if value in JOB_TYPE_DURATION:
            return JOB_TYPE_DURATION[value]
    return ""


def remote_mode_of(row: pd.Series) -> str:
    """Mode de télétravail : "none", "partial", "full" ou "" (inconnu)."""
    wfh = normalize_text(row.get("work_from_home_type"))
    if wfh:
        if "hybrid" in wfh or "partiel" in wfh or "partial" in wfh:
            return "partial"
        if any(
            keyword in wfh
            for keyword in (
                "remote",
                "teletravail",
                "work from home",
                "travail a distance",
            )
        ):
            return "full"
        if "onsite" in wfh or "on site" in wfh or "presentiel" in wfh:
            return "none"

    text = normalize_text(f"{row.get('title')} {row.get('description')}")
    if find_keywords_word(text, list(FULL_REMOTE_KEYWORDS)):
        return "full"
    if find_keywords_word(text, list(PARTIAL_REMOTE_KEYWORDS)):
        return "partial"
    if find_keywords_word(text, list(NO_REMOTE_KEYWORDS)):
        return "none"

    raw = row.get("is_remote")
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return ""
    flag = str(raw).strip().lower()
    if flag in {"true", "1"}:
        return "full"
    if flag in {"false", "0"}:
        return "none"
    return ""


def evaluate_job(row: pd.Series) -> tuple[bool, str]:
    """Décide si une offre est conservée, et pourquoi.

    Renvoie (True/False, motif lisible).
    """
    title = normalize_text(row.get("title"))
    description = normalize_text(row.get("description"))
    company = normalize_text(row.get("company"))

    rejected = find_keywords_word(title, TITLE_REJECT_KEYWORDS)
    if rejected:
        return False, "titre hors sujet : " + ", ".join(rejected)

    rejected_company = find_keywords_word(company, TITLE_REJECT_KEYWORDS)
    if rejected_company:
        return False, "entreprise hors sujet : " + ", ".join(rejected_company)

    if DESCRIPTION_REJECT_KEYWORDS:
        rejected_description = find_keywords_word(
            description, DESCRIPTION_REJECT_KEYWORDS
        )
        if rejected_description:
            return (
                False,
                "description hors sujet : " + ", ".join(rejected_description),
            )

    contracts = contract_types_of(row)
    if (
        ALLOWED_CONTRACT_TYPES
        and contracts
        and not contracts & set(ALLOWED_CONTRACT_TYPES)
    ):
        return False, "contrat exclu : " + ", ".join(sorted(contracts))

    duration = work_duration_of(row)
    if (
        ALLOWED_WORK_DURATIONS
        and duration
        and duration not in ALLOWED_WORK_DURATIONS
    ):
        return False, "durée exclue : " + duration

    remote = remote_mode_of(row)
    if ALLOWED_REMOTE_MODES and remote and remote not in ALLOWED_REMOTE_MODES:
        return False, "télétravail exclu : " + remote

    if not TITLE_KEYWORDS and not DESCRIPTION_KEYWORDS:
        return True, "aucun mot-clé métier (filtre désactivé)"

    title_hits = find_keywords_word(title, TITLE_KEYWORDS)
    if title_hits:
        return True, "titre : " + ", ".join(title_hits)

    description_hits = find_keywords_word(description, DESCRIPTION_KEYWORDS)
    if len(description_hits) >= MIN_DESCRIPTION_HITS:
        return True, "description : " + ", ".join(description_hits[:5])

    return False, "aucun mot-clé métier"


def should_keep(row: pd.Series) -> bool:
    """Version courte : True si l'offre passe le filtre."""
    keep, _ = evaluate_job(row)
    return keep


def filter_jobs(jobs: pd.DataFrame) -> pd.DataFrame:
    """Applique le filtre métier et renvoie les offres conservées.

    Une colonne "match_reason" indique pourquoi chaque offre est gardée.
    """
    reload_settings()

    if jobs.empty:
        logger.info("Filtrage : aucune offre à traiter.")
        return jobs.copy()

    kept_rows: list[pd.Series] = []
    kept_reasons: list[str] = []
    rejected: list[tuple[str, str, str]] = []

    for _, row in jobs.iterrows():
        keep, reason = evaluate_job(row)
        if keep:
            kept_rows.append(row)
            kept_reasons.append(reason)
        else:
            rejected.append(
                (str(row.get("title")), str(row.get("company")), reason)
            )

    if kept_rows:
        result = pd.DataFrame(kept_rows).reset_index(drop=True)
        result["match_reason"] = kept_reasons
    else:
        result = jobs.iloc[0:0].copy()
        result["match_reason"] = pd.Series(dtype="str")

    if "date_posted" in result.columns:
        result = result.sort_values(
            by=["date_posted", "site"],
            ascending=[False, True],
            na_position="last",
        ).reset_index(drop=True)

    logger.info(
        "Filtrage : %s offre(s) -> %s conservée(s) | %s rejetée(s)",
        len(jobs),
        len(result),
        len(rejected),
    )

    reasons = Counter(reason.split(" : ")[0] for _, _, reason in rejected)
    logger.info("Motifs de rejet : %s", dict(reasons))

    for title, company, reason in rejected[:8]:
        logger.info("  rejet | %r | %r | %s", title, company, reason)

    return result

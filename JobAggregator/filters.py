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
télétravail suffisent). Les termes de recherche sont toujours ajoutés aux
mots-clés autorisés : l'utilisateur n'a pas à les recopier.

On ne rejette jamais sur la seule description : une offre dont le titre est
reconnu doit rester, même si sa description parle d'autre chose.

Les comparaisons sont accent-insensibles grâce à normalize_text()
de dedup.py. Les mots-clés sont normalisés à la lecture des réglages et
comparés en respectant les limites de mots : "3d" ne correspond pas à
"3DEXPERIENCE". Un mot-clé de plusieurs mots est une expression complète :
c'est la suite entière qui doit figurer dans le texte, dans l'ordre, jamais un
de ses mots seul ; les articles définis, partitifs et contractés sont ignorés
("pilote de drone" vaut "pilote drone"). Chaque liste (mots-clés Titre,
mots-clés description, interdits Titre, interdits description) a son option
« Expressions complètes uniquement » (bloc `filters` de settings.json) : elle
ignore en plus les mots-clés qui ne sont qu'un morceau d'un terme de recherche.

Appelé par main.py après dedup.py.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Sequence

import pandas as pd

import config
import lexicon
from dedup import normalize_text

logger = logging.getLogger(__name__)

# Nombre de mots-clés spécifiques exigés dans la description quand le
# titre ne contient rien de reconnaissable.
DEFAULT_MIN_DESCRIPTION_HITS = 2

# Listes de mots-clés : chacune a son option « Expressions complètes
# uniquement » (bloc `filters` de settings.json).
KEYWORD_FIELDS: tuple[str, ...] = (
    "title_keywords",
    "description_keywords",
    "reject_keywords",
    "description_reject_keywords",
)

# Expressions complètes uniquement : un mot-clé qui n'est qu'un morceau d'un
# terme de recherche de plusieurs mots est ignoré (le terme est l'expression
# complète), et les générateurs ne découpent plus les expressions.
DEFAULT_WHOLE_EXPRESSIONS: dict[str, bool] = {
    field: False for field in KEYWORD_FIELDS
}

# Mots-clés cherchés dans le TITRE. Vide par défaut : l'outil est
# généraliste, chaque profil renseigne son métier dans l'interface.
DEFAULT_TITLE_KEYWORDS: list[str] = []

# Mots-clés cherchés dans la DESCRIPTION (vide par défaut).
DEFAULT_DESCRIPTION_KEYWORDS: list[str] = []

# Mots-clés interdits, cherchés dans le TITRE uniquement (vide par défaut).
DEFAULT_TITLE_REJECT_KEYWORDS: list[str] = []

# Mots-clés interdits, cherchés dans la DESCRIPTION (vide par défaut).
DEFAULT_DESCRIPTION_REJECT_KEYWORDS: list[str] = []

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
# « alternance » est une valeur ajoutée pour les fiches LinkedIn, qui
# regroupent « Stage / Alternance » dans un même critère.
JOB_TYPE_CONTRACT = {
    "internship": "stage",
    "intern": "stage",
    "alternance": "alternance",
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
    "integralement en teletravail",
    "entierement en teletravail",
    "totalement en teletravail",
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
WHOLE_EXPRESSIONS: dict[str, bool] = dict(DEFAULT_WHOLE_EXPRESSIONS)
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


def normalize_whole_expressions(raw: object) -> dict[str, bool]:
    """Options « Expressions complètes uniquement » des quatre listes.

    Accepte un booléen (les quatre listes suivent la même valeur) ou un
    dictionnaire par champ ; un champ absent vaut False.
    """
    if isinstance(raw, bool):
        return {field: raw for field in KEYWORD_FIELDS}
    if isinstance(raw, dict):
        return {field: bool(raw.get(field, False)) for field in KEYWORD_FIELDS}
    return {field: False for field in KEYWORD_FIELDS}


def _without_fragments(keywords: list[str], references: list[str]) -> list[str]:
    """Mots-clés sans ceux qui ne sont qu'un morceau d'une expression."""
    return [
        keyword
        for keyword in keywords
        if not lexicon.is_fragment(keyword, references)
    ]


def reload_settings() -> None:
    """Recharge les filtres du profil actif (main.py / filter_jobs)."""
    global TITLE_KEYWORDS, DESCRIPTION_KEYWORDS, TITLE_REJECT_KEYWORDS
    global DESCRIPTION_REJECT_KEYWORDS
    global MIN_DESCRIPTION_HITS, WHOLE_EXPRESSIONS
    global ALLOWED_CONTRACT_TYPES, ALLOWED_WORK_DURATIONS, ALLOWED_REMOTE_MODES

    settings = config.load_settings()
    block = settings.get("filters")
    if not isinstance(block, dict):
        block = {}

    WHOLE_EXPRESSIONS = normalize_whole_expressions(block.get("whole_expressions"))

    TITLE_KEYWORDS = _keywords(
        block, "title_keywords", DEFAULT_TITLE_KEYWORDS, allow_empty=True
    )
    DESCRIPTION_KEYWORDS = _keywords(
        block,
        "description_keywords",
        DEFAULT_DESCRIPTION_KEYWORDS,
        allow_empty=True,
    )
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

    if search_keywords and any(WHOLE_EXPRESSIONS.values()):
        # Un mot-clé qui n'est qu'un morceau d'un terme de recherche est
        # ignoré : le terme est l'expression complète, le mot ne vaut pas
        # seul. Champ par champ (« Expressions complètes uniquement »).
        if WHOLE_EXPRESSIONS["title_keywords"]:
            TITLE_KEYWORDS = _without_fragments(TITLE_KEYWORDS, search_keywords)
        if WHOLE_EXPRESSIONS["description_keywords"]:
            DESCRIPTION_KEYWORDS = _without_fragments(
                DESCRIPTION_KEYWORDS, search_keywords
            )
        if WHOLE_EXPRESSIONS["reject_keywords"]:
            TITLE_REJECT_KEYWORDS = _without_fragments(
                TITLE_REJECT_KEYWORDS, search_keywords
            )
        if WHOLE_EXPRESSIONS["description_reject_keywords"]:
            DESCRIPTION_REJECT_KEYWORDS = _without_fragments(
                DESCRIPTION_REJECT_KEYWORDS, search_keywords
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

    Un mot-clé de plusieurs mots est une expression complète : il faut la
    suite entière, dans l'ordre, mais les articles définis, partitifs et
    contractés sont ignorés. « pilote de drone » correspond à « pilote drone »
    et à « pilotes de drones », jamais à « pilote » seul.
    """
    return [
        keyword
        for keyword in keywords
        if lexicon.expression_pattern(keyword).search(text)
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

    « fulltime » n'est qu'une durée de travail : il n'est traduit en CDI que
    si la plateforme ne fournit aucun contrat explicite. Une mission d'intérim
    à temps plein (« temporary, fulltime », cas HelloWork) reste ainsi un
    intérim et non un CDI.
    """
    title_families = _contract_families(normalize_text(row.get("title")))
    if title_families:
        return set(title_families)

    description_families = _contract_families(normalize_text(row.get("description")))
    if len(description_families) == 1:
        return {description_families[0]}
    if description_families:
        return set()

    job_types = job_types_of(row)
    explicit = {
        JOB_TYPE_CONTRACT[value]
        for value in job_types
        if value in JOB_TYPE_CONTRACT and value != "fulltime"
    }
    if explicit:
        return explicit
    return {
        JOB_TYPE_CONTRACT[value]
        for value in job_types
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

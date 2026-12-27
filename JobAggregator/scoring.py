"""scoring.py — Étape 4 : attribution d'un score à chaque offre.

Le filtrage (étape 3) a déjà écarté les métiers hors sujet. Ici, on classe
les offres conservées : les plus pertinentes en premier.

Barème (propre à chaque profil, bloc `scoring` de settings.json) :
    - TITRE : bonus fort pour les intitulés de poste ;
    - DESCRIPTION : bonus par outil ou compétence, plafonné à 60 points pour
      que le titre reste déterminant ;
    - MALUS : mots-clés hors sujet, avec une liste pour le titre et une liste
      pour la description : chacun ne cherche que dans son champ. Un mot-clé
      sanctionné dans le titre n'est pas compté une seconde fois en
      description (un profil qui déclare la même liste des deux côtés garde
      le comportement d'avant la séparation).

Aucun barème n'est fourni par défaut : l'outil est généraliste, chaque profil
définit le sien, de deux façons :
    - à la main dans l'interface (une ligne « mot-clé: points ») ;
    - avec le générateur `generate_from_terms()`, qui part des **termes de
      recherche** du profil (bouton « Générer un scoring ») : chaque terme
      devient un mot-clé de titre, ses mots significatifs aussi, et les mêmes
      termes valent moins de points en description. Les malus restent à la
      main : le générateur ne peut pas deviner ce qui est hors sujet.

On évite le double comptage : si "femme de menage" est trouvé, le mot-clé
plus court "menage" n'est pas compté une seconde fois.

Une colonne "score_details" explique le calcul pour chaque offre.

Appelé par main.py après filters.py.
"""

from __future__ import annotations

import logging
import re

import pandas as pd

import config
from dedup import normalize_text

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# Barème du profil actif (rechargé depuis settings.json par reload_settings)
# --------------------------------------------------------------------------
# Points par mot-clé de TITRE (clés déjà normalisées : minuscules, sans accents).
TITLE_SCORES: dict[str, int] = {}

# --------------------------------------------------------------------------
# Générateur de barème à partir des termes de recherche
# --------------------------------------------------------------------------
# Mots trop génériques pour devenir des mots-clés de scoring.
GENERATOR_STOPWORDS = {
    "a",
    "au",
    "aux",
    "avec",
    "cdd",
    "cdi",
    "chez",
    "dans",
    "de",
    "des",
    "du",
    "en",
    "et",
    "f",
    "h",
    "hf",
    "fh",
    "la",
    "le",
    "les",
    "ou",
    "par",
    "pour",
    "sans",
    "sur",
    "un",
    "une",
}
# Mentions de contrat en fin de terme : « Employé de ménage H/F ».
GENERATOR_TRAILING_TOKENS = {
    "h",
    "f",
    "hf",
    "fh",
    "cdi",
    "cdd",
    "interim",
    "stage",
    "alternance",
    "temps",
    "plein",
    "partiel",
}
TITLE_TERM_SCORE = 50
TITLE_WORD_SCORE = 25
DESCRIPTION_TERM_SCORE = 15
DESCRIPTION_WORD_SCORE = 10
GENERATOR_MIN_WORD = 4
# Acronymes et sigles plus courts que GENERATOR_MIN_WORD mais décisifs pour un
# métier : sans eux, « 3D Artist » ne produisait pas le mot-clé « 3d ».
GENERATOR_SHORT_TOKENS = {
    "2d",
    "3d",
    "3ds",
    "ar",
    "av",
    "bim",
    "cad",
    "cae",
    "cgi",
    "dao",
    "gis",
    "hse",
    "rh",
    "sfx",
    "sig",
    "ue4",
    "ue5",
    "vfx",
    "vr",
    "vj",
    "web",
}

# Points par mot-clé de DESCRIPTION.
DESCRIPTION_SCORES: dict[str, int] = {}

# Plafond du bonus de description (le titre doit rester déterminant).
DESCRIPTION_SCORE_CAP = 60

# Malus du TITRE et de la DESCRIPTION : chaque liste ne cherche que dans son
# champ (points négatifs).
TITLE_PENALTY_SCORES: dict[str, int] = {}
DESCRIPTION_PENALTY_SCORES: dict[str, int] = {}

# Barème par défaut : aucun. L'outil est généraliste, chaque profil définit le
# sien (à la main ou via generate_from_terms).
DEFAULT_TITLE_SCORES: dict[str, int] = {}
DEFAULT_DESCRIPTION_SCORES: dict[str, int] = {}
DEFAULT_TITLE_PENALTY_SCORES: dict[str, int] = {}
DEFAULT_DESCRIPTION_PENALTY_SCORES: dict[str, int] = {}


# Signes moins et tirets typographiques : l'explication du scoring écrit
# « Contrôle de police −30 » (moins U+2212) et une copie depuis un traitement
# de texte amène souvent un tiret demi-cadratin. Sans cette normalisation, la
# ligne n'était pas lue et le bloc se vidait à l'enregistrement.
_DASHES = str.maketrans(
    {
        "\u2212": "-",  # − moins
        "\u2012": "-",  # ‒ figure dash
        "\u2013": "-",  # – tiret demi-cadratin
        "\u2014": "-",  # — tiret cadratin
        "\u2015": "-",  # ― tiret horizontal
        "\u2010": "-",  # ‐ trait d'union
        "\u2011": "-",  # ‑ trait d'union insécable
    }
)

# Forme sans deux-points, telle qu'elle apparaît dans l'explication du scoring
# (« Contrôle de police -30 »). Seul un nombre **négatif** est reconnu, pour ne
# pas lire un mot-clé qui se termine par un nombre (« covid 19 »).
_INLINE_PENALTY = re.compile(r"^(?P<keyword>.+?)\s*(?P<value>-\s*\d+(?:[.,]\d+)?)$")


def _parse_score_line(line: str) -> tuple[str, int] | None:
    """Lit une ligne de barème : « mot-clé: points » ou « mot-clé -30 ».

    Tolère le signe moins typographique et la virgule décimale. Renvoie
    (mot-clé normalisé, points), ou None quand la ligne est illisible.
    """
    text = line.translate(_DASHES).strip()
    if not text:
        return None
    # Deux-points attendu ; un « = » ou une tabulation recopiés depuis un
    # tableur sont acceptés de la même façon.
    separator = ":" if ":" in text else ("=" if "=" in text else "")
    if separator:
        keyword, value = text.rsplit(separator, 1)
    else:
        match = _INLINE_PENALTY.match(text)
        if match is None:
            return None
        keyword, value = match.group("keyword"), match.group("value")
    keyword = normalize_text(keyword)
    if not keyword:
        return None
    number = value.strip().replace(",", ".").replace(" ", "")
    try:
        points = int(float(number))
    except (TypeError, ValueError):
        return None
    return keyword, max(-500, min(500, points))


def invalid_score_lines(raw: object) -> list[str]:
    """Lignes non vides d'un barème texte qui n'ont pas pu être lues.

    L'interface s'en sert pour prévenir au lieu de laisser le bloc se vider
    en silence à l'enregistrement.
    """
    if not isinstance(raw, str):
        return []
    return [
        line.strip()
        for line in raw.splitlines()
        if line.strip() and _parse_score_line(line) is None
    ]


def _clean_scores(raw: object, defaults: dict[str, int]) -> dict[str, int]:
    """Normalise un dictionnaire de points ou un texte « mot-clé: points »."""
    scores: dict[str, int] = {}
    if isinstance(raw, str):
        for line in raw.splitlines():
            parsed = _parse_score_line(line)
            if parsed is None:
                continue
            keyword, points = parsed
            scores[keyword] = points
    elif isinstance(raw, dict):
        for keyword, value in raw.items():
            key = normalize_text(keyword)
            if not key:
                continue
            try:
                points = int(float(value))
            except (TypeError, ValueError):
                continue
            scores[key] = max(-500, min(500, points))
    return scores or dict(defaults)


def _penalty_scores(
    block: dict, key: str, defaults: dict[str, int]
) -> dict[str, int]:
    """Malus d'un champ (titre ou description).

    Les profils enregistrés avant la séparation des malus n'ont qu'une seule
    liste `penalty_scores` : elle vaut alors pour les deux champs, ce qui
    reproduit exactement l'ancien calcul (voir `evaluate_score`).
    """
    if key in block:
        return _clean_scores(block.get(key), defaults)
    legacy = block.get("penalty_scores")
    if legacy is not None:
        return _clean_scores(legacy, defaults)
    return dict(defaults)


def normalize_settings(block: object) -> dict[str, dict[str, int]]:
    """Bloc `scoring` complet : titre, description et malus séparés.

    Sert aux valeurs par défaut, à la lecture de settings.json et à
    l'enregistrement depuis l'interface : l'ancienne liste unique de malus
    `penalty_scores` est reprise dans les deux champs pour ne rien perdre.
    """
    values = block if isinstance(block, dict) else {}
    return {
        "title_scores": _clean_scores(
            values.get("title_scores"), DEFAULT_TITLE_SCORES
        ),
        "description_scores": _clean_scores(
            values.get("description_scores"), DEFAULT_DESCRIPTION_SCORES
        ),
        "title_penalty_scores": _penalty_scores(
            values, "title_penalty_scores", DEFAULT_TITLE_PENALTY_SCORES
        ),
        "description_penalty_scores": _penalty_scores(
            values,
            "description_penalty_scores",
            DEFAULT_DESCRIPTION_PENALTY_SCORES,
        ),
    }


def default_settings() -> dict:
    """Barème par défaut d'un profil neuf (vide), pour l'interface web."""
    return normalize_settings({})


def reload_settings() -> None:
    """Recharge le barème du profil actif depuis settings.json."""
    global TITLE_SCORES, DESCRIPTION_SCORES
    global TITLE_PENALTY_SCORES, DESCRIPTION_PENALTY_SCORES
    block = normalize_settings(config.load_settings().get("scoring"))
    TITLE_SCORES = block["title_scores"]
    DESCRIPTION_SCORES = block["description_scores"]
    TITLE_PENALTY_SCORES = block["title_penalty_scores"]
    DESCRIPTION_PENALTY_SCORES = block["description_penalty_scores"]


reload_settings()


def _term_keywords(raw_term: object) -> tuple[str, list[str]]:
    """Normalise un terme de recherche et en extrait les mots significatifs.

    « Employé de ménage H/F » devient « employe de menage » (la mention de
    contrat finale est retirée) et ses mots significatifs sont « employe »,
    « menage » (« de » est un mot vide).
    """
    term = normalize_text(raw_term)
    if not term:
        return "", []
    tokens = term.split()
    while len(tokens) > 1 and tokens[-1] in GENERATOR_TRAILING_TOKENS:
        tokens.pop()
    words = [
        token
        for token in tokens
        if (len(token) >= GENERATOR_MIN_WORD or token in GENERATOR_SHORT_TOKENS)
        and token not in GENERATOR_STOPWORDS
    ]
    return " ".join(tokens), words


def _add_score(scores: dict[str, int], keyword: str, points: int) -> None:
    """Ajoute un mot-clé en gardant le meilleur score s'il existe déjà."""
    if keyword:
        scores[keyword] = max(scores.get(keyword, 0), points)


def generate_from_terms(
    terms: list[str],
    extra_title: object = (),
    extra_description: object = (),
) -> dict[str, dict[str, int]]:
    """Construit un barème titre + description à partir des termes de recherche.

    Chaque terme devient un mot-clé de titre (50 pts) et de description
    (15 pts) ; ses mots significatifs sont ajoutés plus bas (25 et 10 pts)
    pour rattraper les intitulés formulés autrement. Le pluriel évident
    ajoute son singulier, puisque le rapprochement se fait par sous-chaîne.

    `extra_title` et `extra_description` reçoivent les mots-clés trouvés
    ailleurs (lexique métier embarqué, offres déjà collectées) : ils valent
    les mots significatifs d'un terme (25 et 10 pts), sans jamais dépasser
    les termes saisis eux-mêmes (50 et 15 pts).

    Renvoie {"title_scores": {...}, "description_scores": {...}} triés par
    points décroissants. Les malus ne sont pas générés : le générateur ne
    peut pas deviner ce qui est hors sujet.
    """

    def ordered(scores: dict[str, int]) -> dict[str, int]:
        return dict(sorted(scores.items(), key=lambda item: (-item[1], item[0])))

    title: dict[str, int] = {}
    description: dict[str, int] = {}

    for raw_term in terms:
        term, words = _term_keywords(raw_term)
        if not term:
            continue
        if all(token in GENERATOR_STOPWORDS for token in term.split()):
            continue
        _add_score(title, term, TITLE_TERM_SCORE)
        _add_score(description, term, DESCRIPTION_TERM_SCORE)
        if len(term) > 4 and term[-1] in {"s", "x"}:
            _add_score(title, term[:-1], TITLE_TERM_SCORE)
            _add_score(description, term[:-1], DESCRIPTION_TERM_SCORE)
        for word in words:
            if word == term:
                continue
            _add_score(title, word, TITLE_WORD_SCORE)
            _add_score(description, word, DESCRIPTION_WORD_SCORE)
            # « storyboards » doit aussi attraper « storyboard ».
            if len(word) > 4 and word[-1] in {"s", "x"}:
                _add_score(title, word[:-1], TITLE_WORD_SCORE)
                _add_score(description, word[:-1], DESCRIPTION_WORD_SCORE)

    # Mots-clés venus d'ailleurs (lexique métier, offres déjà collectées) :
    # ils complètent le barème sans prendre la place des termes saisis.
    for source, bucket, points in (
        (extra_title, title, TITLE_WORD_SCORE),
        (extra_description, description, DESCRIPTION_WORD_SCORE),
    ):
        for raw_keyword in source if isinstance(source, (list, tuple, set)) else ():
            keyword = " ".join(normalize_text(raw_keyword).split())
            if not keyword:
                continue
            # Un mot-clé d'un seul caractère (un « c# » de lexique devient
            # « c ») marquerait toutes les annonces. Les expressions courtes
            # comme « permis b », « 3d » ou « rh » restent acceptées.
            if len(keyword) < 2:
                continue
            _add_score(bucket, keyword, points)

    return {
        "title_scores": ordered(title),
        "description_scores": ordered(description),
    }


def generate_keywords_from_terms(terms: list[str]) -> list[str]:
    """Mots-clés autorisés générés à partir des termes de recherche."""
    return list(generate_from_terms(terms)["title_scores"])


def matched_keywords(text: str, scores: dict[str, int]) -> list[str]:
    """Renvoie les mots-clés trouvés, sans compter les sous-chaînes.

    Exemple : si "character artist" est trouvé, "character" est ignoré.
    """
    found = [keyword for keyword in scores if keyword in text]
    return [
        keyword
        for keyword in found
        if not any(keyword != other and keyword in other for other in found)
    ]


def evaluate_score(row: pd.Series) -> tuple[int, str]:
    """Calcule le score d'une offre et l'explique.

    Renvoie (score, détail lisible).
    """
    title = normalize_text(row.get("title"))
    description = normalize_text(row.get("description"))

    title_hits = matched_keywords(title, TITLE_SCORES)
    title_points = sum(TITLE_SCORES[keyword] for keyword in title_hits)

    description_hits = matched_keywords(description, DESCRIPTION_SCORES)
    description_points = min(
        sum(DESCRIPTION_SCORES[keyword] for keyword in description_hits),
        DESCRIPTION_SCORE_CAP,
    )

    title_malus_hits = matched_keywords(title, TITLE_PENALTY_SCORES)
    # Un mot-clé déjà sanctionné dans le titre n'est pas compté une seconde
    # fois en description : un profil qui déclare la même liste des deux côtés
    # (ou un ancien profil à liste unique, voir _penalty_scores) garde le
    # calcul d'avant la séparation.
    description_malus_hits = [
        keyword
        for keyword in matched_keywords(description, DESCRIPTION_PENALTY_SCORES)
        if keyword not in title_malus_hits
    ]
    malus_points = sum(
        TITLE_PENALTY_SCORES[keyword] for keyword in title_malus_hits
    ) + sum(
        DESCRIPTION_PENALTY_SCORES[keyword] for keyword in description_malus_hits
    )

    score = max(0, title_points + description_points + malus_points)

    parts: list[str] = []
    if title_hits:
        parts.append(
            "titre: "
            + ", ".join(f"{keyword} ({TITLE_SCORES[keyword]})" for keyword in title_hits)
        )
    if description_hits:
        top_description = sorted(
            description_hits, key=lambda keyword: -DESCRIPTION_SCORES[keyword]
        )[:5]
        parts.append(
            "description: "
            + ", ".join(
                f"{keyword} ({DESCRIPTION_SCORES[keyword]})"
                for keyword in top_description
            )
        )
    if title_malus_hits:
        parts.append(
            "malus titre: "
            + ", ".join(
                f"{keyword} ({TITLE_PENALTY_SCORES[keyword]})"
                for keyword in title_malus_hits
            )
        )
    if description_malus_hits:
        parts.append(
            "malus description: "
            + ", ".join(
                f"{keyword} ({DESCRIPTION_PENALTY_SCORES[keyword]})"
                for keyword in description_malus_hits
            )
        )

    return score, " | ".join(parts) if parts else "aucun mot-clé"


def score_jobs(jobs: pd.DataFrame) -> pd.DataFrame:
    """Ajoute le score, trie du meilleur au moins bon, renvoie le résultat."""
    reload_settings()
    if jobs.empty:
        logger.info("Scoring : aucune offre à traiter.")
        return jobs.copy()

    scores: list[int] = []
    details: list[str] = []

    for _, row in jobs.iterrows():
        score, detail = evaluate_score(row)
        scores.append(score)
        details.append(detail)

    result = jobs.copy()
    result["score"] = scores
    result["score_details"] = details

    # Tri : score décroissant, puis date la plus récente, puis site.
    # Les colonnes optionnelles sont ajoutées seulement si elles existent
    # (utile pour les tests ou un CSV partiel).
    sort_columns = ["score"]
    sort_ascending = [False]
    if "date_posted" in result.columns:
        sort_columns.append("date_posted")
        sort_ascending.append(False)
    if "site" in result.columns:
        sort_columns.append("site")
        sort_ascending.append(True)

    result = result.sort_values(
        by=sort_columns,
        ascending=sort_ascending,
        na_position="last",
    ).reset_index(drop=True)

    logger.info(
        "Scoring : %s offre(s) | score max %s | médiane %.0f | min %s",
        len(result),
        result["score"].max(),
        result["score"].median(),
        result["score"].min(),
    )
    for _, row in result.head(5).iterrows():
        logger.info(
            "  top | %3s pts | %r | %r | %s",
            row["score"],
            row["title"],
            row["company"],
            row["score_details"],
        )

    return result

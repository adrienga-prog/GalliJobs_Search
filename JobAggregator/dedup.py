"""dedup.py — Étape 2 : déduplication inter-plateformes.

But : la même offre publiée sur LinkedIn, Indeed et Glassdoor ne doit
apparaître qu'une seule fois.

Principe :
    - on construit une clé à partir du titre + de la société + de la ville,
      tout en minuscules, sans accents ni ponctuation
      ("LVCIM" et "LVCim" donnent la même clé) ;
    - dans chaque groupe de doublons, on garde l'offre qui a la
      description la plus complète (en pratique : Indeed ou Glassdoor) ;
    - les champs vides de l'offre conservée sont complétés par les autres
      offres du groupe (salaire, logo, type de contrat...) ;
    - on trace les regroupements dans deux colonnes :
      merged_sites (sites d'origine) et merged_count (nombre d'offres).

La ville fait partie de la clé : deux offres "3D Artist" chez le même
studio, l'une à Paris et l'autre à Lyon, sont deux postes différents.

Appelé par main.py après collector.py.
"""

from __future__ import annotations

import logging
import re
import unicodedata

import pandas as pd

logger = logging.getLogger(__name__)

# Colonnes d'identité : on ne les complète jamais depuis un doublon,
# sinon on mélangerait l'URL d'une plateforme avec l'offre d'une autre.
NO_FILL_COLUMNS = {
    "id",
    "site",
    "job_url",
    "job_url_direct",
    "search_term",
    "dedup_key",
    "description_len",
}

# Ligatures et lettres sans décomposition ASCII : sans cette table, elles
# seraient supprimées et « cœur » (cur) ne reconnaîtrait pas « coeur ».
_TRANSLITERATION = str.maketrans(
    {
        "œ": "oe",
        "Œ": "oe",
        "æ": "ae",
        "Æ": "ae",
        "ß": "ss",
        "ẞ": "ss",
        "ø": "o",
        "Ø": "o",
        "ł": "l",
        "Ł": "l",
        "đ": "d",
        "Đ": "d",
        "ð": "d",
        "Ð": "d",
        "ı": "i",
        "þ": "th",
        "Þ": "th",
        "ħ": "h",
        "Ħ": "h",
        "ŋ": "n",
        "Ŋ": "n",
    }
)


def normalize_text(value: object) -> str:
    """Minuscules, sans accents, sans ponctuation.

    "Ingénieur UNREAL & C++" devient "ingenieur unreal et c" ("&" vaut
    "et"). Les ligatures et les lettres sans décomposition ASCII sont
    translittérées : « cœur » devient « coeur », comme « coeur » écrit en
    toutes lettres.
    """
    if not isinstance(value, str):
        return ""

    # Les plateformes écrivent parfois "&" et parfois "et" :
    # "UNREAL & C++" et "UNREAL et C++" doivent donner la même clé.
    text = value.replace("&", " et ").translate(_TRANSLITERATION)
    text = (
        unicodedata.normalize("NFKD", text)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def extract_city(location: object) -> str:
    """'Rennes, A2, France' -> 'rennes' ; 'Lille, France' -> 'lille'.

    Les plateformes n'écrivent pas la même localisation
    (Indeed ajoute un code de région), on ne garde donc que la ville.
    """
    if not isinstance(location, str):
        return ""
    return normalize_text(location.split(",")[0])


def description_length(row: pd.Series) -> int:
    """Longueur de la description (0 si absente)."""
    description = row.get("description")
    return len(description) if isinstance(description, str) else 0


def dedup_key(row: pd.Series) -> str:
    """Clé d'identification d'une offre entre plateformes."""
    title = normalize_text(row.get("title"))
    company = normalize_text(row.get("company"))

    # Sans titre ou sans société, impossible d'affirmer que deux offres
    # sont identiques : on les garde séparées.
    if not title or not company:
        return f"unique-{row.name}"

    city = extract_city(row.get("location"))
    return f"{title}|{company}|{city}"


def is_missing(value: object) -> bool:
    """True si la valeur est vide (None, NaN, chaîne vide...)."""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()

    try:
        # Les stubs pandas restreignent isna() aux scalaires, alors qu'à
        # l'exécution pandas accepte n'importe quel objet (listes, etc.).
        return bool(pd.isna(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


def merge_group(group: pd.DataFrame) -> pd.Series:
    """Fusionne un groupe de doublons en une seule offre.

    Le groupe est déjà trié : la première ligne est celle qui a la
    description la plus complète. Les champs vides sont ensuite complétés
    par les autres lignes du groupe.
    """
    merged = group.iloc[0].copy()

    for column in group.columns:
        if column in NO_FILL_COLUMNS or not is_missing(merged[column]):
            continue
        for value in group[column].iloc[1:]:
            if not is_missing(value):
                merged[column] = value
                break

    sites = sorted(group["site"].dropna().unique())
    merged["merged_sites"] = ",".join(sites)
    merged["merged_count"] = len(group)
    return merged


def dedupe_jobs(jobs: pd.DataFrame) -> pd.DataFrame:
    """Supprime les doublons entre plateformes et renvoie les offres uniques."""
    if jobs.empty:
        logger.info("Déduplication : aucune offre à traiter.")
        return jobs.copy()

    work = jobs.copy()
    work["description_len"] = work.apply(description_length, axis=1)
    work["dedup_key"] = work.apply(dedup_key, axis=1)

    # La description la plus complète en premier : elle sera conservée.
    work = work.sort_values("description_len", ascending=False, kind="stable")

    rows: list[pd.Series] = []
    examples: list[tuple[str, str, str]] = []
    duplicate_groups = 0

    for _, group in work.groupby("dedup_key", sort=False):
        rows.append(merge_group(group))
        if len(group) > 1:
            duplicate_groups += 1
            if len(examples) < 5:
                examples.append(
                    (
                        str(group.iloc[0]["title"]),
                        str(group.iloc[0]["company"]),
                        "/".join(sorted(group["site"].dropna().unique())),
                    )
                )

    result = pd.DataFrame(rows)
    result = result.drop(columns=["dedup_key", "description_len"])

    if "date_posted" in result.columns:
        result = result.sort_values(
            by=["date_posted", "site"],
            ascending=[False, True],
            na_position="last",
        )

    result = result.reset_index(drop=True)

    removed = len(jobs) - len(result)
    logger.info(
        "Déduplication : %s offre(s) -> %s offre(s) | %s doublon(s) supprimé(s) "
        "dans %s groupe(s)",
        len(jobs),
        len(result),
        removed,
        duplicate_groups,
    )
    for title, company, sites in examples:
        logger.info("  fusion | %r | %r | %s", title, company, sites)

    return result

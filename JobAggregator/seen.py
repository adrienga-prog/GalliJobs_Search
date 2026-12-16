"""seen.py — Étape 5 : suivi des offres déjà vues (data/jobs_seen.json).

But : ne jamais notifier deux fois la même offre, sauf si elle a été
republiée avec une date de publication plus récente.

Principe :
    - chaque offre reçoit une clé stable : titre + société + ville
      normalisés (la même que pour la déduplication) ;
    - data/jobs_seen.json mémorise, pour chaque clé, la date de publication
      connue, la première et la dernière fois qu'elle a été vue, les sites ;
    - au passage suivant :
        * clé inconnue                         -> "nouvelle"
        * clé connue, date identique/ancienne  -> "deja_vue"
        * clé connue, date plus récente        -> "repostee"
    - si une offre n'a ni titre ni société exploitables, on utilise son URL
      comme clé (et à défaut son numéro de ligne).

La colonne "seen_status" est ajoutée au DataFrame. Le fichier JSON est
écrit de façon atomique (fichier temporaire puis remplacement) pour éviter
un fichier à moitié écrit en cas d'interruption.

Appelé par main.py après scoring.py.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from collections import Counter
from pathlib import Path

import pandas as pd

import config
from dedup import extract_city, normalize_text

logger = logging.getLogger(__name__)

SEEN_VERSION = 1

STATUS_NEW = "nouvelle"
STATUS_REPOSTED = "repostee"
STATUS_ALREADY_SEEN = "deja_vue"


def clean_text(value: object) -> str:
    """Chaîne utilisable ("" si None, NaN...)."""
    return value.strip() if isinstance(value, str) else ""


def as_iso_date(value: object) -> str:
    """Date au format AAAA-MM-JJ (chaîne, date ou datetime), sinon ""."""
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, str) and len(value) >= 10:
        text = value.strip()
        if len(text) >= 10 and text[4] == "-" and text[7] == "-":
            return text[:10]
    return ""


def seen_key(row: pd.Series) -> str:
    """Clé stable d'une offre entre deux exécutions."""
    title = normalize_text(row.get("title"))
    company = normalize_text(row.get("company"))

    if title and company:
        city = extract_city(row.get("location"))
        return f"{title}|{company}|{city}"

    url = clean_text(row.get("job_url"))
    if url:
        return f"url:{url}"

    return f"url:inconnue-{row.name}"


def load_seen(path: Path | None = None) -> dict:
    """Charge l'historique. Fichier absent ou illisible -> historique vide."""
    path = path or config.JOBS_SEEN_JSON

    if not path.exists():
        logger.info("Suivi : %s n'existe pas encore, historique vide.", path)
        return {"version": SEEN_VERSION, "jobs": {}}

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), dict):
            raise ValueError("structure inattendue")
        return data
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        backup = path.with_name(
            f"{path.name}.corrompu-{dt.datetime.now():%Y%m%d-%H%M%S}"
        )
        try:
            path.replace(backup)
            backup_text = f"sauvegarde dans {backup}"
        except OSError:
            backup_text = "sauvegarde impossible"

        logger.error(
            "Suivi : %s illisible (%s), historique réinitialisé (%s). "
            "Attention : des offres déjà vues pourront être renvoyées.",
            path,
            exc,
            backup_text,
        )
        return {"version": SEEN_VERSION, "jobs": {}}


def save_seen(seen: dict, path: Path | None = None) -> None:
    """Écrit l'historique de façon atomique."""
    path = path or config.JOBS_SEEN_JSON
    path.parent.mkdir(parents=True, exist_ok=True)

    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(seen, file, ensure_ascii=False, indent=2, sort_keys=True)
        file.write("\n")
    temporary.replace(path)

    logger.info(
        "Suivi : %s offre(s) mémorisée(s) dans %s", len(seen["jobs"]), path
    )


def mark_and_update(
    jobs: pd.DataFrame,
    path: Path | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Ajoute "seen_status" à chaque offre et met à jour l'historique.

    Ne sauvegarde rien : c'est main.py qui appelle save_seen() après
    l'export du CSV, pour que le fichier CSV et l'historique restent
    cohérents.
    """
    seen = load_seen(path)
    entries: dict = seen["jobs"]

    if jobs.empty:
        logger.info("Suivi : aucune offre à traiter.")
        return jobs.copy(), seen

    today = dt.date.today().isoformat()
    statuses: list[str] = []

    for _, row in jobs.iterrows():
        key = seen_key(row)
        posted = as_iso_date(row.get("date_posted"))
        entry = entries.get(key)

        if entry is None:
            status = STATUS_NEW
            site = clean_text(row.get("site"))
            entries[key] = {
                "title": clean_text(row.get("title"))[:200],
                "company": clean_text(row.get("company"))[:200],
                "date_posted": posted,
                "first_seen": today,
                "last_seen": today,
                "sites": [site] if site else [],
            }
        else:
            stored = as_iso_date(entry.get("date_posted"))

            if posted and stored and posted > stored:
                status = STATUS_REPOSTED
                entry["date_posted"] = posted
            else:
                status = STATUS_ALREADY_SEEN
                if posted and not stored:
                    entry["date_posted"] = posted

            entry["last_seen"] = today
            sites = set(entry.get("sites") or [])
            site = clean_text(row.get("site"))
            if site:
                sites.add(site)
            entry["sites"] = sorted(sites)

        statuses.append(status)

    result = jobs.copy()
    result["seen_status"] = statuses

    counts = Counter(statuses)
    logger.info(
        "Suivi : %s nouvelle(s) | %s repostée(s) | %s déjà vue(s)",
        counts[STATUS_NEW],
        counts[STATUS_REPOSTED],
        counts[STATUS_ALREADY_SEEN],
    )

    fresh = result[result["seen_status"] != STATUS_ALREADY_SEEN]
    for _, row in fresh.head(5).iterrows():
        logger.info(
            "  %s | %r | %r | %s pts",
            row["seen_status"],
            row.get("title"),
            row.get("company"),
            row.get("score"),
        )

    return result, seen

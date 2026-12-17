"""run_history.py — journal des collectes terminées (data/run_history.jsonl).

Contrairement à ``run_summary.json``, remplacé à chaque passage, ce fichier
s'ajoute : une ligne JSON par collecte terminée (profil, horodatage et
compteurs). L'interface y lit les statistiques cumulées du panneau
« Historique » : offres envoyées vers Discord, nombre de collectes effectuées,
dernière collecte, etc.

Le fichier grossit d'environ 200 octets par collecte (moins de 1 Mo par an au
rythme d'un passage toutes les deux heures) : aucune rotation n'est nécessaire.
Une ligne illisible est ignorée, le reste du journal reste exploitable.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterable
from datetime import datetime
from typing import Any

import config

HISTORY_FILE = config.DATA_DIR / "run_history.jsonl"


def _as_int(value: Any) -> int:
    """Entier utilisable (0 si la valeur est absente ou invalide)."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def record(profile: str, values: dict[str, Any]) -> dict[str, Any] | None:
    """Ajoute une collecte terminée au journal. Ne lève jamais.

    ``values`` contient les compteurs du passage (``offers_found``,
    ``new_offers``, ``discord_sent``...) ; le profil et l'horodatage sont
    ajoutés ici et priment sur d'éventuelles clés homonymes.
    """
    now = time.time()
    payload = {
        **values,
        "profile": str(profile or "").strip(),
        "finished_at": now,
        "finished_display": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
    }
    try:
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        with HISTORY_FILE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except OSError:
        return None
    return payload


def entries(limit: int | None = None) -> list[dict[str, Any]]:
    """Collectes du journal, de la plus ancienne à la plus récente.

    ``limit`` ne garde que les dernières entrées (lecture bornée). Un fichier
    absent renvoie une liste vide.
    """
    try:
        with HISTORY_FILE.open("r", encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError:
        return []

    if limit is not None and limit > 0:
        lines = lines[-limit:]

    result: list[dict[str, Any]] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            result.append(item)
    return result


def _entry_day(item: dict[str, Any]) -> str:
    """Jour (AAAA-MM-JJ) d'une entrée, d'après son horodatage."""
    finished_at = item.get("finished_at")
    if not isinstance(finished_at, (int, float, str)):
        return ""
    try:
        return datetime.fromtimestamp(float(finished_at)).strftime("%Y-%m-%d")
    except (OSError, OverflowError, ValueError):
        return ""


def summarize_items(
    items: Iterable[dict[str, Any]], today: str | None = None
) -> dict[str, Any]:
    """Statistiques cumulées d'une liste d'entrées de collecte.

    Accepte aussi bien les lignes du journal que le contenu de
    ``run_summary.json`` (mêmes clés ``finished_at``/``discord_sent``...), ce
    qui permet d'afficher la dernière collecte connue avant l'arrivée du
    journal.
    """
    rows = [item for item in items if isinstance(item, dict)]
    day = today or datetime.now().strftime("%Y-%m-%d")
    same_day = [item for item in rows if _entry_day(item) == day]
    last = rows[-1] if rows else None
    return {
        "collections": len(rows),
        "collections_today": len(same_day),
        "discord_sent": sum(_as_int(item.get("discord_sent")) for item in rows),
        "discord_sent_today": sum(
            _as_int(item.get("discord_sent")) for item in same_day
        ),
        "discord_failed": sum(_as_int(item.get("discord_failed")) for item in rows),
        "new_offers": sum(_as_int(item.get("new_offers")) for item in rows),
        "new_offers_today": sum(_as_int(item.get("new_offers")) for item in same_day),
        "last": (
            {
                "profile": str(last.get("profile") or ""),
                "finished_display": str(last.get("finished_display") or ""),
                "new_offers": _as_int(last.get("new_offers")),
                "discord_sent": _as_int(last.get("discord_sent")),
            }
            if last is not None
            else None
        ),
    }


def summarize(
    profile: str | None = None, today: str | None = None
) -> dict[str, Any]:
    """Statistiques cumulées du journal, éventuellement pour un seul profil."""
    rows = entries()
    if profile:
        wanted = str(profile).strip().lower()
        rows = [
            item
            for item in rows
            if str(item.get("profile") or "").strip().lower() == wanted
        ]
    return summarize_items(rows, today)

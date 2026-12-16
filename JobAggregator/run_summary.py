"""run_summary.py — résumé chiffré de la dernière collecte.

Le pipeline écrit ce fichier à la fin de chaque collecte. L'interface le lit
via /api/run et l'affiche dans le panneau « Collecte » lorsque la collecte est
terminée. Il est remplacé à chaque nouveau passage.

Un second fichier conserve le dernier résumé **de chaque profil** : une
collecte « tous les profils » enchaîne plusieurs passages, et le panneau doit
pouvoir afficher un bloc de résultats par profil une fois le lot terminé.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import config

SUMMARY_FILE = config.DATA_DIR / "run_summary.json"
SUMMARIES_FILE = config.DATA_DIR / "run_summaries.json"


def _read_json(path: Path) -> dict[str, Any] | None:
    """Charge un fichier JSON objet, ou None s'il est absent/illisible."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data: dict[str, Any]) -> bool:
    """Écrit un fichier JSON de façon atomique. Ne lève jamais."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
        return True
    except OSError:
        return False


def clear() -> None:
    """Supprime le résumé courant (les résumés par profil sont conservés)."""
    try:
        SUMMARY_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def clear_all() -> None:
    """Supprime le résumé courant et les résumés par profil (nouveau lot)."""
    clear()
    try:
        SUMMARIES_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def write(profile: str, values: dict[str, Any]) -> dict[str, Any] | None:
    """Écrit le résumé de façon atomique. Ne lève jamais."""
    payload = {
        "profile": profile,
        "finished_at": time.time(),
        "finished_display": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        **values,
    }
    if not _write_json(SUMMARY_FILE, payload):
        return None

    # Historique par profil (collecte « tous les profils »).
    stored = _read_json(SUMMARIES_FILE) or {}
    stored[profile] = payload
    _write_json(SUMMARIES_FILE, stored)
    return payload


def read() -> dict[str, Any] | None:
    """Dernier résumé, ou None s'il est absent/illisible."""
    return _read_json(SUMMARY_FILE)


def read_all(profiles: list[str] | None = None) -> list[dict[str, Any]]:
    """Derniers résumés par profil, dans l'ordre demandé.

    ``profiles`` restreint le résultat aux profils d'un même lot et fixe leur
    ordre (une liste vide ne renvoie rien). Sans historique par profil
    (ancienne version), on retombe sur le résumé courant s'il correspond à un
    profil demandé.
    """
    stored = _read_json(SUMMARIES_FILE) or {}
    if not stored:
        single = read()
        if single is None:
            return []
        if profiles is not None and single.get("profile") not in profiles:
            return []
        return [single]

    order = list(stored) if profiles is None else list(profiles)
    result: list[dict[str, Any]] = []
    for slug in order:
        item = stored.get(slug)
        if isinstance(item, dict):
            result.append(item)
    return result


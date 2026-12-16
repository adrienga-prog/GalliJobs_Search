"""debug_log.py — option globale de journal de débogage.

Le réglage est stocké dans data/debug.json. Quand il est activé, main.py
ajoute un handler DEBUG dans logs/debug.log en plus des logs habituels.
Le fichier peut être téléchargé depuis l'interface (bouton du header) afin
de le transmettre en cas de problème.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import config

SETTINGS_FILE = config.DATA_DIR / "debug.json"
LOG_FILE = config.LOG_DIR / "debug.log"


def _env_value() -> bool | None:
    """Valeur forcée par JOBSPY_DEBUG, si la variable est définie."""
    value = os.environ.get("JOBSPY_DEBUG")
    if value is None:
        return None
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load(path: Path | None = None) -> bool:
    """Lit le réglage persistant (False si absent ou illisible)."""
    path = path or SETTINGS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(data, dict) and data.get("enabled") is True


def enabled() -> bool:
    """Réglage effectif : variable d'environnement prioritaire, sinon fichier."""
    forced = _env_value()
    return forced if forced is not None else load()


def ensure_log() -> Path:
    """Crée le fichier de debug s'il n'existe pas encore."""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not LOG_FILE.exists() or LOG_FILE.stat().st_size == 0:
        LOG_FILE.write_text(
            "=== Journal de débogage GalliJobs Search ===\n"
            f"Créé le {datetime.now():%d/%m/%Y %H:%M:%S}\n\n",
            encoding="utf-8",
        )
    return LOG_FILE


def save(enabled_value: bool, path: Path | None = None) -> dict:
    """Enregistre le réglage global et renvoie son état."""
    path = path or SETTINGS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps({"enabled": bool(enabled_value)}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
    if enabled_value:
        ensure_log()
    return status()


def status() -> dict:
    """État affiché par l'interface (sans exposer le contenu du journal)."""
    exists = LOG_FILE.is_file()
    return {
        "enabled": load(),
        "path": str(LOG_FILE),
        "exists": exists,
        "size": LOG_FILE.stat().st_size if exists else 0,
    }

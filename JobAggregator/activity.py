"""activity.py — journal d'activité par profil.

Le pipeline écrit ici les événements importants (nouvelles annonces, envois
Discord, avertissements et erreurs : site inaccessible, DataDome, HTTP
4xx/5xx, exception…) dans ``data/profiles/<profil>/activity.jsonl``.
L'interface affiche les dernières entrées dans une table compacte ; un clic
ouvre le détail complet.

Le journal est volontairement distinct des logs techniques : il ne contient
que les événements utiles au suivi, avec un résumé d'une ligne et un détail
complet. Il est limité en taille et en nombre d'entrées.
"""

from __future__ import annotations

import json
import logging
import os
import re
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

import config
import profiles

logger = logging.getLogger(__name__)

JOURNAL_NAME = "activity.jsonl"
MAX_ENTRIES = 500
MAX_BYTES = 512_000
SUMMARY_CHARS = 240
DETAIL_CHARS = 20_000

# Messages normaux (run sans offre, etc.) : inutile de remplir le journal.
_ROUTINE_PREFIXES = (
    "aucune offre à exporter",
    "aucune offre collectée",
    "aucune nouvelle offre",
)

# Les erreurs brutes de JobSpy pour un 429 font doublon avec le résumé écrit
# par collector.py : on ne garde qu'une entrée lisible dans le journal.
_RATE_LIMIT_PATTERN = re.compile(
    r"\b(?:429|999)\b|too many requests|rate.?limit|limite les requêtes",
    re.IGNORECASE,
)

_LEVEL_LABELS = {
    "DEBUG": "Débogage",
    "INFO": "info",
    "WARNING": "Avertissement",
    "ERROR": "Erreur",
    "CRITICAL": "Critique",
}

_SITE_LABELS = (
    ("apec", "APEC"),
    ("linkedin", "LinkedIn"),
    ("indeed", "Indeed"),
    ("glassdoor", "Glassdoor"),
    ("hellowork", "HelloWork"),
    ("wttj", "WTTJ"),
    ("welcometothejungle", "WTTJ"),
    ("profilculture", "Profil Culture"),
    ("afjv", "AFJV"),
    ("jooble", "Jooble"),
    ("artstation", "ArtStation"),
    ("discord", "Discord"),
    ("geo", "Géocodage"),
    ("proxy", "Proxy"),
    ("__main__", "Pipeline"),
    ("pipeline", "Pipeline"),
    ("collector", "Collecte"),
    ("scoring", "Scoring"),
    ("seen", "Suivi"),
)


def journal_path(profile: str | None = None) -> Path:
    """Chemin du journal du profil (profil actif par défaut)."""
    slug = profiles.slugify(profile or config.PROFILE_NAME)
    return config.PROFILES_DIR / slug / JOURNAL_NAME


def _category(source: str, message: str) -> str:
    """Libellé lisible de la source (APEC, LinkedIn, Discord…)."""
    haystack = f"{source} {message}".lower()
    for needle, label in _SITE_LABELS:
        if needle in haystack:
            return label
    return source or "Pipeline"


def _summary(message: str) -> str:
    """Résumé d'une ligne : premier texte non vide, espaces normalisés."""
    for line in str(message or "").splitlines():
        text = " ".join(line.split())
        if text:
            return text[:SUMMARY_CHARS]
    return "(message vide)"


def _details(message: str) -> str:
    text = str(message or "").strip()
    return text[:DETAIL_CHARS]


def _entry(
    level: str,
    source: str,
    message: str,
    details: str | None = None,
) -> dict[str, Any]:
    normalized = str(level or "WARNING").upper()
    full_details = _details(details if details is not None else message)
    summary = _summary(message)
    return {
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "level": normalized,
        "level_label": _LEVEL_LABELS.get(normalized, normalized),
        "source": source or "pipeline",
        "category": _category(source, message),
        "summary": summary,
        "details": full_details or summary,
    }


def _prune(path: Path) -> None:
    """Garde au plus MAX_ENTRIES lignes et environ MAX_BYTES."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines(
            keepends=True
        )
        if path.stat().st_size <= MAX_BYTES and len(lines) <= MAX_ENTRIES:
            return
        kept = lines[-MAX_ENTRIES:]
        temporary = path.with_suffix(
            path.suffix + f".{os.getpid()}.tmp"
        )
        temporary.write_text("".join(kept), encoding="utf-8")
        temporary.replace(path)
    except OSError:
        # Le journal ne doit jamais faire échouer la collecte.
        pass


def record(
    level: str,
    source: str,
    message: str,
    details: str | None = None,
    profile: str | None = None,
) -> dict[str, Any] | None:
    """Ajoute une entrée au journal du profil. Ne lève jamais."""
    try:
        path = journal_path(profile)
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = _entry(level, source, message, details)
        line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line)
        _prune(path)
        return entry
    except OSError:
        logger.debug("Journal d'activité indisponible", exc_info=True)
        return None


def _normalized_entry(value: object) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    source = str(value.get("source") or "pipeline")
    message = str(value.get("summary") or value.get("message") or "")
    level = str(value.get("level") or "WARNING").upper()
    return {
        "timestamp": str(value.get("timestamp") or ""),
        "level": level,
        "level_label": str(
            value.get("level_label") or _LEVEL_LABELS.get(level, level)
        ),
        "source": source,
        "category": str(value.get("category") or _category(source, message)),
        "summary": _summary(message),
        "details": str(value.get("details") or message),
    }


def load(profile: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    """Dernières entrées du profil, de la plus récente à la plus ancienne."""
    path = journal_path(profile)
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    count = max(1, min(int(limit), MAX_ENTRIES))
    entries: list[dict[str, Any]] = []
    for line in lines[-count * 2 :]:
        try:
            entry = _normalized_entry(json.loads(line))
        except (json.JSONDecodeError, TypeError):
            continue
        if entry is not None:
            entries.append(entry)

    entries = entries[-count:]
    entries.reverse()
    return entries


def clear(profile: str | None = None) -> int:
    """Vide le journal du profil et renvoie le nombre d'entrées supprimées."""
    path = journal_path(profile)
    count = len(load(profile, limit=MAX_ENTRIES))
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return 0
    return count


def clear_all() -> tuple[int, int]:
    """Vide les journaux de tous les profils.

    Renvoie (nombre d'entrées supprimées, nombre de profils parcourus).
    """
    names = profiles.list_profiles()
    deleted = sum(clear(name) for name in names)
    return deleted, len(names)


def _is_routine(message: str) -> bool:
    text = " ".join(str(message or "").lower().split())
    return any(text.startswith(prefix) for prefix in _ROUTINE_PREFIXES)


def _is_jobspy_rate_limit(record_value: logging.LogRecord, message: str) -> bool:
    """Vrai pour le message brut « response status code 429 » de JobSpy.

    collector.py écrit déjà un résumé plus lisible pour ce même incident.
    """
    if not record_value.name.startswith("jobspy"):
        return False
    return bool(_RATE_LIMIT_PATTERN.search(message))


def _is_jobspy_detail_timeout(record_value: logging.LogRecord, message: str) -> bool:
    """Vrai pour le message brut d'une fiche non téléchargée (délai JobSpy).

    collector.py regroupe ces délais en un seul avertissement par site et par
    passage : la ligne « job … » de JobSpy n'apporte rien de plus.
    """
    if not record_value.name.startswith("jobspy"):
        return False
    text = str(message or "").lower()
    return "curl: (28)" in text or "timed out" in text


class JobspyDetailTimeoutFilter(logging.Filter):
    """Retire les lignes « job … timed out » de JobSpy des sorties de log.

    collector.py regroupe ces délais en un seul avertissement par site et par
    passage ; les lignes brutes n'ajoutent que du bruit dans les journaux.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - le filtre ne doit jamais casser
            return True
        return not _is_jobspy_detail_timeout(record, message)


class ActivityHandler(logging.Handler):
    """Handler qui recopie les WARNING/ERROR/CRITICAL dans le journal."""

    def __init__(self, profile: str | None = None) -> None:
        super().__init__(level=logging.WARNING)
        self.profile = profile

    # Le paramètre ne peut pas s'appeler « record » : il masquerait la fonction
    # record() du module.
    def emit(self, record_value: logging.LogRecord) -> None:  # type: ignore[override]
        try:
            if record_value.name == __name__ or record_value.name.startswith(
                "activity."
            ):
                return
            if record_value.levelno < logging.WARNING:
                return
            message = record_value.getMessage()
            if _is_routine(message):
                return
            if _is_jobspy_rate_limit(record_value, message):
                return
            if _is_jobspy_detail_timeout(record_value, message):
                return
            details = message
            if record_value.exc_info:
                details += "\n\n" + "".join(
                    traceback.format_exception(*record_value.exc_info)
                )
            record(
                record_value.levelname,
                record_value.name,
                message,
                details,
                profile=self.profile,
            )
        except Exception:  # noqa: BLE001 - le logging ne doit jamais casser
            self.handleError(record_value)


def attach_logger(profile: str | None = None) -> ActivityHandler:
    """Branche le journal sur le logger racine (idempotent pour ce process)."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if isinstance(handler, ActivityHandler):
            root.removeHandler(handler)
    handler = ActivityHandler(profile)
    root.addHandler(handler)
    return handler

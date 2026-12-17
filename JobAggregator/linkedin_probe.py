"""linkedin_probe.py — mesure des recherches LinkedIn (tentatives, 429, délais).

JobSpy interroge LinkedIn page par page (``start=0``, ``start=10``…) avec une
pause aléatoire de 3 à 7 s. Un 429 peut donc arriver dès la première page ou
après plusieurs pages réussies. Ce module enregistre une ligne JSON par
recherche LinkedIn dans ``data/linkedin_probe.jsonl`` :

- rang de la recherche dans le run (1re, 2e…) ;
- nombre de requêtes HTTP réellement envoyées et leur statut ;
- rang du premier 429 dans la recherche (1 = dès la 1re page) ;
- délais entre pages et entre recherches, temps depuis le début du run ;
- nombre d'offres obtenues avant le blocage.

La mesure est indépendante du journal de débogage : le compteur écoute
temporairement le logger ``urllib3.connectionpool`` (remis à son niveau
d'origine ensuite). Désactivable avec ``GALLIJOBS_LINKEDIN_PROBE=0``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime
from typing import Any

import config

PROBE_FILE = config.DATA_DIR / "linkedin_probe.jsonl"
MAX_BYTES = 1_000_000
MAX_ENTRIES = 5_000
BLOCKED_STATUSES = {429, 999}

logger = logging.getLogger(__name__)

_HTTP_RE = re.compile(
    r'"GET (?P<path>[^"]*seeMoreJobPostings/search[^"]*) HTTP/1\.[01]" '
    r"(?P<status>\d{3})"
)

_STATE: dict[str, Any] = {
    "run_id": None,
    "profile": None,
    "run_started_at": None,
    "query_index": 0,
    "last_query_ended_at": None,
}


def enabled() -> bool:
    """Mesure active ? (``GALLIJOBS_LINKEDIN_PROBE=0`` pour la couper)."""
    raw = os.environ.get("GALLIJOBS_LINKEDIN_PROBE", "").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).astimezone().isoformat(
        timespec="seconds"
    )


def begin_run(profile: str | None = None) -> None:
    """Réinitialise les compteurs au début d'un passage de collecte."""
    started = time.time()
    name = profile or config.PROFILE_NAME
    _STATE.update(
        run_id=f"{name}-{datetime.fromtimestamp(started):%Y%m%d-%H%M%S}",
        profile=name,
        run_started_at=started,
        query_index=0,
        last_query_ended_at=None,
    )


class _LinkedinRequestCounter(logging.Handler):
    """Compte les GET de pagination LinkedIn et leurs statuts HTTP."""

    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.requests: list[tuple[float, int]] = []

    def emit(self, record: logging.LogRecord) -> None:
        if not record.name.startswith("urllib3"):
            return
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - logging ne doit jamais casser
            return
        match = _HTTP_RE.search(message)
        if match is None:
            return
        self.requests.append((float(record.created), int(match.group("status"))))


class LinkedinQuery:
    """Mesure d'une recherche LinkedIn (une valeur de ``search_term``)."""

    def __init__(self, profile: str | None, search_term: str) -> None:
        started = time.time()
        _STATE["query_index"] += 1
        self.profile = profile or config.PROFILE_NAME
        self.search_term = search_term
        self.run_id = _STATE["run_id"]
        self.query_index = int(_STATE["query_index"])
        self.started_at = started
        self.since_previous_query = (
            started - float(_STATE["last_query_ended_at"])
            if _STATE["last_query_ended_at"]
            else None
        )
        self.since_run_start = (
            started - float(_STATE["run_started_at"])
            if _STATE["run_started_at"]
            else None
        )
        self._closed = False
        self._handler: _LinkedinRequestCounter | None = None
        self._http_logger = logging.getLogger("urllib3.connectionpool")
        self._previous_level = self._http_logger.level
        try:
            handler = _LinkedinRequestCounter()
            self._http_logger.setLevel(logging.DEBUG)
            self._http_logger.addHandler(handler)
            self._handler = handler
        except Exception:  # noqa: BLE001 - la mesure est optionnelle
            logger.debug("Sonde LinkedIn : handler indisponible", exc_info=True)

    def _release(self) -> None:
        if self._handler is None:
            return
        try:
            self._http_logger.removeHandler(self._handler)
            self._http_logger.setLevel(self._previous_level)
        except Exception:  # noqa: BLE001
            logger.debug("Sonde LinkedIn : handler déjà retiré", exc_info=True)
        self._handler = None

    def finish(
        self,
        offers: int = 0,
        blocked: bool = False,
        error: bool = False,
    ) -> dict[str, Any] | None:
        """Clôt la mesure et écrit une ligne JSON (idempotent)."""
        if self._closed:
            return None
        self._closed = True
        requests = list(self._handler.requests) if self._handler else []
        self._release()

        ended = time.time()
        _STATE["last_query_ended_at"] = ended

        statuses = [status for _, status in requests]
        first_blocked = next(
            (
                index
                for index, status in enumerate(statuses, start=1)
                if status in BLOCKED_STATUSES
            ),
            None,
        )
        intervals = [
            round(later[0] - earlier[0], 2)
            for earlier, later in zip(requests, requests[1:], strict=False)
        ]
        record = {
            "timestamp": _iso(ended),
            "run_id": self.run_id,
            "profile": self.profile,
            "query_index": self.query_index,
            "search_term": self.search_term,
            "started_at": _iso(self.started_at),
            "ended_at": _iso(ended),
            "duration_s": round(ended - self.started_at, 2),
            "since_previous_query_s": (
                round(self.since_previous_query, 2)
                if self.since_previous_query is not None
                else None
            ),
            "since_run_start_s": (
                round(self.since_run_start, 2)
                if self.since_run_start is not None
                else None
            ),
            "http_requests": len(statuses),
            "http_ok": sum(1 for status in statuses if status == 200),
            "http_statuses": statuses,
            "first_429_attempt": first_blocked,
            "inter_http_s": intervals,
            "offers": int(offers),
            "blocked": bool(blocked) or first_blocked is not None,
            "error": bool(error),
        }
        _append(record)
        return record


def start_query(search_term: str) -> LinkedinQuery | None:
    """Démarre la mesure d'une recherche LinkedIn (None si désactivée)."""
    if not enabled():
        return None
    if _STATE["run_started_at"] is None:
        begin_run()
    return LinkedinQuery(_STATE["profile"], search_term)


def _append(record: dict[str, Any]) -> None:
    """Ajoute une ligne JSON et limite la taille du fichier. Ne lève jamais."""
    try:
        PROBE_FILE.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        with PROBE_FILE.open("a", encoding="utf-8") as handle:
            handle.write(line)
        if PROBE_FILE.stat().st_size > MAX_BYTES:
            lines = PROBE_FILE.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines(keepends=True)
            PROBE_FILE.write_text(
                "".join(lines[-MAX_ENTRIES:]), encoding="utf-8"
            )
    except OSError:
        logger.debug("Sonde LinkedIn indisponible", exc_info=True)


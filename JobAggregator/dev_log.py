"""dev_log.py — journal de développement permanent (toujours actif).

Écrit tout ce que voit le programme (niveau DEBUG, tous les loggers) dans
``logdev_temp/gallijobs.log``, à la racine de l'installation. Aucun réglage à
activer : il sert à comprendre un plantage ou une mise à jour qui tourne mal,
même quand l'interface ne répond plus et que ``logs/`` n'est plus accessible
depuis la page.

Chaque ligne est écrite et vidée immédiatement : un processus tué brutalement
laisse quand même ses dernières traces.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
import threading
import time
import traceback
from pathlib import Path
from types import TracebackType

import config

HANDLER_NAME = "gallijobs-devlog"
MAX_BYTES = 2_000_000
BACKUP_COUNT = 3
# Loggers très bavards au niveau DEBUG (une ligne par image, par requête) : ils
# sont limités à INFO pour que le journal reste lisible.
NOISY_LOGGERS = ("urllib3", "PIL", "asyncio", "charset_normalizer")

_RESOLVED: Path | None = None


def _resolve() -> Path:
    """Chemin du journal : ``logdev_temp/`` si possible, sinon ``logs/dev/``.

    Le dossier est créé au besoin. Si la racine de l'installation interdit
    l'écriture, le journal se replie sous ``logs/`` plutôt que de disparaître.
    """
    global _RESOLVED
    if _RESOLVED is not None:
        return _RESOLVED
    for directory in (config.DEV_LOG_DIR, config.LOG_DIR / "dev"):
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
        _RESOLVED = directory / "gallijobs.log"
        return _RESOLVED
    _RESOLVED = config.DEV_LOG_FILE
    return _RESOLVED


def path() -> Path:
    """Emplacement réel du journal permanent (dossier créé au besoin)."""
    return _resolve()


class _QuietFilter(logging.Filter):
    """Garde les messages utiles : INFO+ partout, DEBUG hors bruit technique."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno >= logging.INFO:
            return True
        return not record.name.startswith(NOISY_LOGGERS)


def _formatter() -> logging.Formatter:
    return logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        "%Y-%m-%d %H:%M:%S",
    )


def log(message: str) -> None:
    """Écrit une ligne directe dans le journal permanent (sans configuration)."""
    target = _resolve()
    try:
        with target.open("a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')}  {message}\n")
            handle.flush()
    except OSError:
        pass


def _install_handler() -> None:
    root = logging.getLogger()
    for handler in list(root.handlers):
        if handler.get_name() == HANDLER_NAME:
            root.removeHandler(handler)
            handler.close()
    handler = logging.handlers.RotatingFileHandler(
        _resolve(),
        maxBytes=MAX_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.set_name(HANDLER_NAME)
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(_formatter())
    handler.addFilter(_QuietFilter())
    root.addHandler(handler)
    if root.level > logging.DEBUG:
        root.setLevel(logging.DEBUG)


def _excepthook(
    exc_type: type[BaseException],
    exc_value: BaseException,
    tb: TracebackType | None,
) -> None:
    """Trace les exceptions non rattrapées (interface et collectes)."""
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, tb)
        return
    log("EXCEPTION NON RATTRAPEE : " + "".join(
        traceback.format_exception(exc_type, exc_value, tb)
    ).rstrip())
    sys.__excepthook__(exc_type, exc_value, tb)


def _thread_excepthook(args: threading.ExceptHookArgs) -> None:
    log(
        f"EXCEPTION DANS LE THREAD {args.thread.name if args.thread else '?'} : "
        + "".join(
            traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
        ).rstrip()
    )


def setup() -> Path:
    """Branche le journal permanent sur le logger racine (idempotent).

    Renvoie le chemin réel du fichier. À appeler tôt dans chaque processus :
    les lignes suivantes (démarrage, version, dossier) sont alors conservées
    même si le processus est tué.
    """
    try:
        _install_handler()
    except OSError:
        return path()
    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook
    return path()

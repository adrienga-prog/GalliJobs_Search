"""run_state.py — état de la collecte en cours, y compris hors interface.

L'interface web ne voit que les processus qu'elle lance elle-même. Les tâches
Windows (Collecte_<profil>.bat) démarrent main.py séparément : main.py écrit
donc ce petit fichier d'état pour que le panneau « Collecte » puisse aussi
s'afficher et se fermer correctement après une collecte planifiée.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime

import config

STATE_FILE = config.DATA_DIR / "run_state.json"
# Un seul passage de collecte à la fois (tâches planifiées et interface) :
# évite que deux profils se chevauchent et brouillent l'état affiché.
LOCK_FILE = config.DATA_DIR / "collecte.lock"
LOCK_MAX_AGE_SECONDS = 6 * 3600

# L'interface tourne souvent sans console (pythonw) : taskkill doit rester
# invisible. Le drapeau n'existe que sous Windows (0 ailleurs).
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _as_int(value: object) -> int:
    """Entier d'un PID (0 si la valeur est absente ou invalide)."""
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def _display(timestamp: float | None) -> str | None:
    if not timestamp:
        return None
    try:
        return datetime.fromtimestamp(float(timestamp)).strftime(
            "%d/%m/%Y %H:%M:%S"
        )
    except (OSError, OverflowError, TypeError, ValueError):
        return None


def _read() -> dict | None:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _write(data: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE_FILE.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(STATE_FILE)


def pid_alive(pid: object) -> bool:
    """True si le PID existe encore (Windows et Unix)."""
    value = _as_int(pid)
    if value <= 0:
        return False

    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, value)
            if not handle:
                return False
            try:
                code = ctypes.c_ulong()
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return code.value == 259  # STILL_ACTIVE
                return True
            finally:
                kernel32.CloseHandle(handle)
        except (AttributeError, OSError):
            return False

    try:
        os.kill(value, 0)
    except OSError:
        return False
    return True


def begin(profile: str) -> None:
    """Marque le début d'une collecte pour le profil courant."""
    started = time.time()
    _write(
        {
            "running": True,
            "dismissed": False,
            "profile": profile,
            "pid": os.getpid(),
            "started_at": started,
            "started_display": _display(started),
            "finished_at": None,
            "finished_display": None,
            "returncode": None,
            "error": None,
        }
    )


def finish_current(returncode: int = 0, error: str | None = None) -> None:
    """Termine l'état de la collecte du processus courant (idempotent)."""
    data = _read()
    if not data or int(data.get("pid") or 0) != os.getpid():
        return
    if not data.get("running"):
        return
    finished = time.time()
    data.update(
        running=False,
        finished_at=finished,
        finished_display=_display(finished),
        returncode=int(returncode),
        error=error,
    )
    _write(data)


def finish_pid(pid: object, returncode: int = -1, error: str | None = None) -> None:
    """Termine une collecte externe après un arrêt demandé par l'interface."""
    data = _read()
    if not data or _as_int(data.get("pid")) != _as_int(pid):
        return
    finished = time.time()
    data.update(
        running=False,
        finished_at=finished,
        finished_display=_display(finished),
        returncode=int(returncode),
        error=error,
    )
    _write(data)


def snapshot() -> dict | None:
    """État courant, avec détection d'un processus disparu sans fin propre."""
    data = _read()
    if not data:
        return None
    running = bool(data.get("running"))
    if running and not pid_alive(data.get("pid")):
        running = False
        finished = data.get("finished_at") or time.time()
        data.update(
            running=False,
            finished_at=finished,
            finished_display=data.get("finished_display") or _display(finished),
            returncode=(
                data.get("returncode")
                if data.get("returncode") is not None
                else -1
            ),
            error=data.get("error")
            or "Processus de collecte interrompu sans fin propre.",
        )
    data["running"] = running
    data.setdefault("dismissed", False)
    return data


def set_dismissed(value: bool) -> bool:
    """Masque ou réaffiche une collecte terminée sans la supprimer."""
    data = _read()
    if not data:
        return False
    if value and data.get("running") and pid_alive(data.get("pid")):
        return False
    data["dismissed"] = bool(value)
    _write(data)
    return True


def clear() -> bool:
    """Supprime l'état terminé. Refuse de supprimer une collecte active."""
    data = _read()
    if data and data.get("running") and pid_alive(data.get("pid")):
        return False
    try:
        STATE_FILE.unlink(missing_ok=True)
    except OSError:
        return False
    return True


def terminate(pid: object) -> bool:
    """Arrête une collecte externe (et ses enfants si possible)."""
    try:
        value = int(pid)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    if not pid_alive(value):
        return False
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(value), "/T", "/F"],
                capture_output=True,
                timeout=15,
                creationflags=CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return True
    try:
        os.kill(value, 15)
    except OSError:
        return False
    return True


def _lock_data() -> dict | None:
    """Contenu brut du verrou de collecte (même s'il est périmé)."""
    try:
        data = json.loads(LOCK_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def lock_holder() -> dict | None:
    """Collecte en cours d'après le verrou (None si libre ou verrou périmé)."""
    data = _lock_data()
    if not data:
        return None
    if not pid_alive(data.get("pid")):
        return None
    started = float(data.get("started_at") or 0)
    if started and time.time() - started > LOCK_MAX_AGE_SECONDS:
        return None
    return data


def _write_lock(profile: str) -> bool:
    """Crée le verrou de façon atomique (échoue s'il existe déjà)."""
    started = time.time()
    payload = {
        "profile": profile,
        "pid": os.getpid(),
        "started_at": started,
        "started_display": _display(started),
    }
    try:
        descriptor = os.open(
            str(LOCK_FILE), os.O_CREAT | os.O_EXCL | os.O_WRONLY
        )
    except OSError:
        return False
    try:
        os.write(
            descriptor,
            (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"),
        )
    finally:
        os.close(descriptor)
    return True


def acquire_lock(
    profile: str,
    wait_seconds: float = 0.0,
    poll_seconds: float = 5.0,
) -> tuple[bool, dict | None]:
    """Réserve la collecte (une seule à la fois).

    Renvoie ``(True, None)`` quand le verrou est pris, sinon
    ``(False, holder)`` avec les informations du passage en cours. Avec
    ``wait_seconds > 0``, attend la libération du verrou (les passages
    planifiés s'enchaînent au lieu de se chevaucher).
    """
    try:
        LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False, None

    deadline = time.monotonic() + max(0.0, float(wait_seconds))
    while True:
        if _write_lock(profile):
            return True, None
        holder = lock_holder()
        if holder is None:
            # Verrou orphelin (processus mort, fichier illisible) : remplacé.
            try:
                LOCK_FILE.unlink(missing_ok=True)
            except OSError:
                pass
            if _write_lock(profile):
                return True, None
            holder = _lock_data()
        if time.monotonic() >= deadline:
            return False, holder
        time.sleep(max(0.2, float(poll_seconds)))


def release_lock() -> bool:
    """Libère le verrou du processus courant (idempotent)."""
    data = _lock_data()
    if data is not None and int(data.get("pid") or 0) != os.getpid():
        return False
    try:
        LOCK_FILE.unlink(missing_ok=True)
    except OSError:
        return False
    return True

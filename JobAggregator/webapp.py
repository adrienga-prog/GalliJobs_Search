"""webapp.py — Interface web locale pour les réglages de JobAggregator.

Lancement :
    python webapp.py
    python webapp.py --port 9000 --no-browser

Fonctionnalités :
    - lecture / écriture des réglages du profil actif
      (data/profiles/<profil>/settings.json) ;
    - gestion des profils de recherche (création, duplication, sélection,
      suppression) ;
    - affichage de l'état (offres déjà vues, fichiers, webhook) ;
    - journal d'activité par profil
      (data/profiles/<profil>/activity.jsonl) ;
    - option de journal de débogage (`logs/debug.log`) ;
    - suppression de l'historique du profil (jobs_seen.json).

Aucune dépendance supplémentaire : http.server de la bibliothèque standard.
Les réglages enregistrés sont appliqués au prochain lancement de
main.py --profile <profil>.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from jobspy.model import Site

import activity
import config
import corpus_keywords
import debug_log
import dev_log
import discord_sender
import filters
import lexicon
import profiles
import run_history
import run_state
import run_summary
import scheduling
import scoring
import ui_theme
import updater
from dedup import normalize_text

logger = logging.getLogger("webapp")

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"
IMG_DIR = BASE_DIR / "Img"

# L'interface peut tourner sans console (pythonw). Les processus console
# lancés depuis Python (collecte, redémarrage) doivent rester invisibles : sans
# ce drapeau, Windows ouvre une fenêtre noire. 0 sur les systèmes non Windows.
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

ALLOWED_SITES = [site.value for site in Site] + list(config.CUSTOM_SITES)
WEBHOOK_PREFIXES = (
    "https://discord.com/api/webhooks/",
    "https://discordapp.com/api/webhooks/",
    "https://ptb.discord.com/api/webhooks/",
    "https://canary.discord.com/api/webhooks/",
)
STATE = {"profile": config.PROFILE_NAME}
SERVER: ThreadingHTTPServer | None = None
# Le serveur d'interface peut être arrêté depuis la page, mais la page doit
# pouvoir le redémarrer. Un second serveur local très léger reste donc actif
# sur ce port uniquement pour l'action « Démarrer le serveur ».
SERVER_HOST = "127.0.0.1"
SERVER_PORT = 8000
CONTROL_PORT = 8765
CONTROL_SERVER: ThreadingHTTPServer | None = None
# Évite que l'arrêt demandé depuis l'interface ferme aussi le contrôle local.
CONTROL_KEEPALIVE = False
UPDATE_THREAD: threading.Thread | None = None
# Démarrage du serveur dans ce processus : la page s'en sert pour annoncer une
# relance (ou un rallumage) au lieu de le deviner.
SERVER_STARTED_AT = time.time()

# Le backoffice est réservé à l'appareil dont une carte réseau porte une adresse
# MAC donnée. Sans adresse configurée, il est désactivé (pastille absente,
# routes /admin en 403). La valeur n'est jamais versionnée : elle vient de
# GALLIJOBS_BACKOFFICE_MAC ou, à défaut, de data/backoffice_mac.txt.
BACKOFFICE_MAC_ENV = "GALLIJOBS_BACKOFFICE_MAC"
BACKOFFICE_MAC_FILE_NAME = "backoffice_mac.txt"
# Durée de validité d'une résolution MAC déjà réussie (secondes) : le backoffice
# charge plusieurs ressources, une seule lecture de la table ARP suffit.
MAC_CACHE_TTL = 30.0
_MAC_CACHE: dict[str, tuple[float, frozenset[str]]] = {}
# Pages et ressources du backoffice, puis les écritures qu'il utilise ; la
# lecture de /api/ui reste ouverte car la page des réglages applique le thème.
BACKOFFICE_PATHS = ("/admin", "/admin.html", "/admin.css", "/admin.js")
BACKOFFICE_POST_PATHS = ("/api/ui", "/api/ui/reset")

RUN_LOG = config.LOG_DIR / "webapp_run.log"
# Étape en cours de la collecte lancée par l'interface (écrite par main.py).
RUN_PROGRESS = config.DATA_DIR / "webapp_progress.json"
RUN_LOCK = threading.Lock()
RUN = {
    "process": None,
    "handle": None,
    "profile": None,
    "profiles": [],
    "started_at": None,
    "finished_at": None,
    "returncode": None,
    "dismissed": False,
    "queue": [],
    "queue_total": 0,
}
STATIC_FILES = {
    "/": ("settings.html", "text/html; charset=utf-8"),
    "/manual.html": ("manual.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    # Backoffice de personnalisation (textes et couleurs de la page).
    "/admin": ("admin.html", "text/html; charset=utf-8"),
    "/admin.html": ("admin.html", "text/html; charset=utf-8"),
    "/admin.css": ("admin.css", "text/css; charset=utf-8"),
    "/admin.js": ("admin.js", "application/javascript; charset=utf-8"),
}
IMAGE_FILES = {
    "/Img/Clair.png": ("Clair.png", "image/png"),
    "/Img/Sombre.png": ("Sombre.png", "image/png"),
    "/Img/Favicon.png": ("Favicon.png", "image/png"),
    # Alias court utilisé par la balise <link rel="icon"> des pages.
    "/favicon.png": ("Favicon.png", "image/png"),
}


def _seen_stats(path: Path | None = None) -> dict[str, int]:
    """Compteurs d'un jobs_seen.json (profil actif par défaut).

    ``total`` : offres du registre. ``today`` : offres dont ``first_seen`` est
    la date du jour, c'est-à-dire découvertes par la ou les collectes du jour.
    """
    path = path or config.JOBS_SEEN_JSON
    stats = {"total": 0, "today": 0}
    if not path.exists():
        return stats
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return stats
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, dict):
        return stats
    today = datetime.now().strftime("%Y-%m-%d")
    stats["total"] = len(jobs)
    stats["today"] = sum(
        1
        for entry in jobs.values()
        if isinstance(entry, dict) and str(entry.get("first_seen") or "") == today
    )
    return stats


def _seen_count(path: Path | None = None) -> int:
    """Nombre d'offres dans un jobs_seen.json (profil actif par défaut)."""
    return _seen_stats(path)["total"]


def _history_payload(slug: str) -> dict:
    """Statistiques du panneau « Historique » pour un profil.

    Le journal cumulatif (run_history.jsonl) fait foi. Tant qu'aucune collecte
    n'y figure — cas d'une mise à jour récente —, le résumé de la dernière
    collecte sert de repli pour ne pas afficher des compteurs à zéro.
    """
    stats = run_history.summarize(slug)
    if stats["collections"]:
        return stats
    latest = run_summary.read()
    if latest and profiles.slugify(str(latest.get("profile") or "")) == slug:
        return run_history.summarize_items([latest])
    return stats


def _read_webhook() -> str:
    """URL du webhook du profil actif (chaîne vide si absent)."""
    try:
        return config.DISCORD_WEBHOOK_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _shared_webhook_profiles() -> list[str]:
    """Autres profils qui utilisent la même URL de webhook que le profil actif.

    Deux profils branchés sur le même webhook envoient leurs annonces dans le
    même salon Discord, sans que le message dise d'où il vient : l'interface
    le signale sous le champ du webhook.
    """
    current = _read_webhook()
    if not current:
        return []
    shared: list[str] = []
    for name in profiles.list_profiles():
        if name == config.PROFILE_NAME:
            continue
        try:
            other = (
                profiles.profile_dir(name) / "discord_webhook.txt"
            ).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if other and other == current:
            shared.append(name)
    return shared


def _read_apec_cookie() -> str:
    """Cookie APEC commun aux profils (chaîne vide si absent)."""
    try:
        return config.APEC_COOKIE_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _ensure_ready() -> None:
    """Prépare les profils, sélectionne le profil actif et recharge les filtres."""
    profiles.ensure_profiles()
    available = profiles.list_profiles()
    if not available:
        profiles.ensure_profile(config.DEFAULT_PROFILE)
        available = profiles.list_profiles()

    profile = STATE.get("profile")
    # Au démarrage de session, aucun JOBSPY_PROFILE n'est fourni : on reprend
    # le dernier profil utilisé. Un redémarrage depuis l'interface transmet, lui,
    # le profil actif dans l'environnement.
    if not os.environ.get("JOBSPY_PROFILE"):
        stored = profiles.load_active_profile()
        if stored:
            profile = stored

    if profile not in available:
        profile = (
            config.DEFAULT_PROFILE
            if config.DEFAULT_PROFILE in available
            else available[0]
        )

    _apply_profile(profile)


def _apply_profile(slug: str) -> None:
    """Active un profil, recharge ses réglages et le mémorise pour la prochaine fois."""
    STATE["profile"] = slug
    config.set_profile(slug)
    filters.reload_settings()
    profiles.save_active_profile(slug)


def profiles_payload() -> dict:
    names = profiles.list_profiles()
    enabled = {name: profiles.is_profile_enabled(name) for name in names}
    return {
        "profiles": names,
        "current": STATE["profile"],
        "favorites": profiles.favorite_profiles(),
        "enabled": enabled,
        "enabled_profiles": [name for name in names if enabled[name]],
    }


PROFILE_BUNDLE_FORMAT = "gallijobs-profile"
PROFILE_BUNDLE_VERSION = 1
# Export de plusieurs profils dans un seul fichier : une liste de bundles.
PROFILES_BUNDLE_FORMAT = "gallijobs-profiles"
PROFILES_BUNDLE_VERSION = 1
# Blocs de réglages repris d'un export ; le reste du fichier est ignoré.
PROFILE_BUNDLE_BLOCKS = ("search", "filters", "scoring", "discord", "schedule")


def export_profile(name: str) -> dict | None:
    """Export d'un profil : réglages et webhook Discord.

    Renvoie None si le profil n'existe pas. L'historique, les CSV et le
    cookie APEC (commun à tous les profils) ne sont pas inclus.
    """
    slug = profiles.slugify(name)
    folder = config.PROFILES_DIR / slug
    if not slug or not folder.is_dir():
        return None
    webhook_url = ""
    try:
        webhook_url = (folder / "discord_webhook.txt").read_text(
            encoding="utf-8"
        ).strip()
    except OSError:
        webhook_url = ""
    return {
        "format": PROFILE_BUNDLE_FORMAT,
        "version": PROFILE_BUNDLE_VERSION,
        "profile": slug,
        "settings": config.load_settings(folder / "settings.json"),
        "webhook_url": webhook_url,
    }


def _imported_settings(raw: object) -> dict:
    """Blocs de réglages retenus d'un export (dictionnaires connus seulement)."""
    settings: dict = {}
    if not isinstance(raw, dict):
        return settings
    for block in PROFILE_BUNDLE_BLOCKS:
        value = raw.get(block)
        if isinstance(value, dict):
            settings[block] = dict(value)
    return settings


def _unique_profile_slug(base: str) -> str:
    """Slug libre pour un profil importé (« exemple », « exemple-2 »…)."""
    base = profiles.slugify(base) or "profil"
    candidate = base
    index = 2
    while (config.PROFILES_DIR / candidate).exists():
        candidate = f"{base}-{index}"
        index += 1
    return candidate


def import_profiles(payload: object) -> tuple[list[str], list[str]]:
    """Crée les profils d'un fichier d'export. Renvoie (créés, erreurs).

    Accepte un bundle seul, une liste de bundles, ou un export groupé
    (``{"profiles": [...]}``) produit par la sélection multiple.
    """
    if isinstance(payload, dict) and isinstance(payload.get("profiles"), list):
        bundles = list(payload["profiles"])
    elif isinstance(payload, list):
        bundles = list(payload)
    else:
        bundles = [payload]

    created: list[str] = []
    errors: list[str] = []
    for bundle in bundles:
        slug, bundle_errors = import_profile(bundle)
        if slug is None:
            errors.extend(bundle_errors)
        else:
            created.append(slug)
    return created, errors


def import_profile(bundle: object) -> tuple[str | None, list[str]]:
    """Crée un profil depuis un export. Renvoie (slug créé, erreurs).

    Les réglages sont repris tels quels (blocs connus), sans passer par la
    validation de l'interface : un export de profil vierge reste valide.
    """
    if not isinstance(bundle, dict):
        return None, ["Fichier de profil invalide."]
    if bundle.get("format") != PROFILE_BUNDLE_FORMAT:
        return None, ["Ce fichier n'est pas un export de profil GalliJobs Search."]
    if bundle.get("version") != PROFILE_BUNDLE_VERSION:
        return None, ["Version d'export non prise en charge."]
    raw_settings = bundle.get("settings")
    if not isinstance(raw_settings, dict):
        return None, ["Les réglages sont absents de l'export."]
    webhook_url = str(bundle.get("webhook_url") or "").strip()
    if webhook_url and not webhook_url.startswith(WEBHOOK_PREFIXES):
        return None, ["L'URL du webhook Discord est invalide."]

    name = str(bundle.get("profile") or "").strip()
    slug = _unique_profile_slug(name or "profil")
    try:
        slug = profiles.ensure_profile(slug)
        folder = config.PROFILES_DIR / slug
        temporary = (folder / "settings.json").with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(
                _imported_settings(raw_settings), ensure_ascii=False, indent=2
            )
            + "\n",
            encoding="utf-8",
        )
        temporary.replace(folder / "settings.json")
        webhook_file = folder / "discord_webhook.txt"
        if webhook_url:
            webhook_file.write_text(webhook_url + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        # Le profil vient d'être créé : on retire le dossier partiel.
        shutil.rmtree(config.PROFILES_DIR / slug, ignore_errors=True)
        profiles.collect_bat(slug).unlink(missing_ok=True)
        return None, [str(exc)]
    return slug, []


def _open_debug_journal() -> dict:
    """Ouvre le journal de débogage (fichier) et son dossier, sans doublon.

    Le script PowerShell réutilise la fenêtre du dossier déjà ouverte, réactive
    celle du fichier et la recharge si le journal a changé (Notepad).
    """
    path = debug_log.ensure_log()
    script = BASE_DIR / "Ouvrir_journal.ps1"
    if script.is_file():
        try:
            subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-WindowStyle",
                    "Hidden",
                    "-File",
                    str(script),
                    "-Path",
                    str(path),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as exc:
            logger.warning("Ouverture du journal impossible : %s", exc)
    else:
        os.startfile(str(path))  # type: ignore[attr-defined]
    logger.info("Journal de débogage ouvert : %s", path)
    return {"ok": True, "path": str(path)}


def status_payload() -> dict:
    """État des fichiers et du webhook (sans jamais exposer l'URL)."""
    webhook_configured = bool(os.environ.get("DISCORD_WEBHOOK_URL", "").strip())
    if not webhook_configured:
        try:
            webhook_configured = bool(
                config.DISCORD_WEBHOOK_FILE.read_text(encoding="utf-8").strip()
            )
        except OSError:
            webhook_configured = False

    files = []
    for path in (
        config.JOBS_RAW_CSV,
        config.JOBS_DEDUPED_CSV,
        config.JOBS_FILTERED_CSV,
        config.JOBS_SEEN_JSON,
    ):
        if path.exists():
            stat = path.stat()
            files.append(
                {
                    "name": path.name,
                    "size": stat.st_size,
                    "modified": datetime.fromtimestamp(stat.st_mtime).strftime(
                        "%d/%m/%Y %H:%M"
                    ),
                }
            )

    seen = _seen_stats()

    return {
        "seen_count": seen["total"],
        "seen_today": seen["today"],
        "seen_file_exists": config.JOBS_SEEN_JSON.exists(),
        "history": _history_payload(profiles.slugify(STATE["profile"])),
        "webhook_configured": webhook_configured,
        "webhook_shared_profiles": _shared_webhook_profiles(),
        "apec_cookie_configured": bool(
            _read_apec_cookie()
            or os.environ.get("APEC_COOKIE", "").strip()
            or str(config.APEC_COOKIE or "").strip()
        ),
        "settings_file_exists": config.SETTINGS_FILE.exists(),
        "files": files,
    }


def activity_payload(limit: int = 200) -> dict:
    """Journal d'activité du profil actif (entrées récentes d'abord)."""
    slug = profiles.slugify(STATE["profile"])
    entries = activity.load(slug, limit=limit)
    path = activity.journal_path(slug)
    try:
        journal = path.relative_to(BASE_DIR).as_posix()
    except ValueError:
        journal = str(path)
    return {
        "profile": slug,
        "entries": entries,
        "count": len(entries),
        "journal": journal,
    }


def reset_seen() -> int:
    """Supprime l'historique des offres déjà vues. Renvoie le nombre supprimé."""
    count = _seen_count()
    if config.JOBS_SEEN_JSON.exists():
        config.JOBS_SEEN_JSON.unlink()
    return count


def reset_all_seen() -> tuple[int, int]:
    """Supprime l'historique de tous les profils.

    Renvoie (nombre d'offres supprimées, nombre de profils traités).
    """
    total = 0
    names = profiles.list_profiles()
    for name in names:
        path = config.PROFILES_DIR / name / "jobs_seen.json"
        total += _seen_count(path)
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    return total, len(names)


def _decode_log_line(raw: bytes) -> str:
    """Décode une ligne de journal UTF-8 ou écrite par la console Windows."""
    for offset in range(4):
        try:
            return raw[offset:].decode("utf-8-sig" if offset == 0 else "utf-8")
        except UnicodeDecodeError:
            continue
    for encoding in ("cp1252", "cp850"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _decode_log_bytes(data: bytes) -> str:
    """Décode un journal mêlant UTF-8 et cp1252, ligne par ligne.

    Le décodage est choisi pour chaque ligne : un décodage global produirait
    des caractères invalides sur la partie écrite dans l'autre encodage.
    """
    return "\n".join(_decode_log_line(line) for line in data.split(b"\n"))


def _tail(path: Path, max_lines: int = 150, max_bytes: int = 200_000) -> list[str]:
    """Dernières lignes d'un fichier de log (lecture limitée)."""
    if not path.exists():
        return []
    try:
        with path.open("rb") as file:
            file.seek(0, os.SEEK_END)
            size = file.tell()
            file.seek(max(0, size - max_bytes))
            data = file.read()
    except OSError:
        return []

    text = _decode_log_bytes(data)
    return text.splitlines()[-max_lines:]


def _read_progress() -> dict | None:
    """Dernière étape publiée par main.py (None si absente ou illisible)."""
    if not RUN_PROGRESS.exists():
        return None
    try:
        data = json.loads(RUN_PROGRESS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None

    try:
        step = int(data.get("step") or 0)
        total = int(data.get("total") or 0)
    except (TypeError, ValueError):
        return None

    label = str(data.get("label") or "").strip()
    if total <= 0 or not label:
        return None
    return {
        "step": step,
        "total": total,
        "label": label,
        "done": bool(data.get("done")),
    }


def _spawn_run_locked(profile: str, append: bool = False) -> None:
    """Démarre main.py pour un profil (appelé avec RUN_LOCK)."""
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        RUN_PROGRESS.unlink(missing_ok=True)
    except OSError:
        pass
    run_summary.clear()
    handle = RUN_LOG.open("ab" if append else "wb")
    if append:
        try:
            handle.write(
                (
                    f"\n=== {datetime.now():%d/%m/%Y %H:%M:%S} | "
                    f"profil={profile} ===\n"
                ).encode("utf-8")
            )
            handle.flush()
        except OSError:
            pass

    environment = dict(os.environ)
    environment["PYTHONIOENCODING"] = "utf-8"
    environment["JOBSPY_DEBUG"] = "1" if debug_log.enabled() else "0"
    environment["JOBSPY_PROGRESS_FILE"] = str(RUN_PROGRESS)
    # Marqueur explicite : main.py sait que le panneau est déjà suivi par RUN.
    environment["GALLIJOBS_WEBAPP_RUN"] = "1"

    command = [sys.executable, str(BASE_DIR / "main.py"), "--profile", profile]
    try:
        process = subprocess.Popen(
            command,
            cwd=str(BASE_DIR),
            stdout=handle,
            stderr=subprocess.STDOUT,
            env=environment,
            # La sortie part dans le journal : aucune console nécessaire, même
            # quand l'interface tourne sans fenêtre (pythonw).
            creationflags=CREATE_NO_WINDOW,
        )
    except OSError:
        handle.close()
        raise

    RUN.update(
        process=process,
        handle=handle,
        profile=profile,
        started_at=time.time(),
        finished_at=None,
        returncode=None,
        dismissed=False,
    )


def _finish_run_locked() -> None:
    """Marque la collecte terminée et démarre le profil suivant éventuel."""
    process = RUN["process"]
    if process is None:
        return

    code = process.poll()
    if code is None:
        return

    RUN["returncode"] = code
    handle = RUN["handle"]
    if handle is not None:
        try:
            handle.close()
        except OSError:
            pass

    RUN["process"] = None
    RUN["handle"] = None

    queue = RUN.get("queue") or []
    while queue:
        next_profile = queue.pop(0)
        try:
            _spawn_run_locked(next_profile, append=True)
            return
        except OSError:
            logger.exception(
                "Impossible de lancer le profil suivant : %s", next_profile
            )

    RUN["finished_at"] = time.time()


def _status_locked() -> dict:
    running = RUN["process"] is not None
    started = RUN["started_at"]
    end = RUN["finished_at"] if not running else time.time()
    elapsed = int(end - started) if started else 0

    return {
        "has_run": started is not None,
        "running": running,
        "profile": RUN["profile"],
        "started_at": (
            datetime.fromtimestamp(started).strftime("%d/%m/%Y %H:%M:%S")
            if started
            else None
        ),
        "elapsed_seconds": elapsed,
        "returncode": RUN["returncode"],
        "progress": _read_progress(),
        "queue_remaining": len(RUN.get("queue") or []),
        "queue_total": RUN.get("queue_total", 0),
        "log_tail": _tail(RUN_LOG),
        "summary": None if running else run_summary.read(),
        "source": "manual",
        "profiles": list(RUN.get("profiles") or []),
        # Un bloc de résultat par profil : renseigné au fil d'une collecte
        # « tous les profils », donc disponible même si le lot est en cours.
        "summaries": run_summary.read_all(
            RUN.get("profiles") or ([RUN["profile"]] if RUN["profile"] else [])
        ),
        "dismissed": bool(RUN.get("dismissed")) and started is not None,
    }


def _external_status(snapshot: dict) -> dict:
    """Statut d'une collecte lancée hors interface (tâche planifiée)."""
    slug = profiles.slugify(str(snapshot.get("profile") or STATE["profile"]))
    started = float(snapshot.get("started_at") or 0)
    running = bool(snapshot.get("running"))
    end = time.time() if running else float(snapshot.get("finished_at") or time.time())
    log_path = config.LOG_DIR / f"collecte_{slug}.log"
    if not log_path.exists():
        log_path = config.LOG_DIR / "aggregator.log"
    started_display = snapshot.get("started_display")
    if not started_display and started:
        try:
            started_display = datetime.fromtimestamp(started).strftime(
                "%d/%m/%Y %H:%M:%S"
            )
        except (OSError, OverflowError, ValueError):
            started_display = None
    # Résumé du profil, uniquement s'il provient bien de ce passage (un run
    # planifié interrompu ne doit pas afficher le résumé de la veille).
    def _from_this_run(item: dict) -> bool:
        try:
            return float(item.get("finished_at") or 0) >= started
        except (TypeError, ValueError):
            return False

    summaries = (
        [item for item in run_summary.read_all([slug]) if _from_this_run(item)]
        if not running
        else []
    )
    return {
        "has_run": True,
        "running": running,
        "profile": slug,
        "started_at": started_display,
        "elapsed_seconds": max(0, int(end - started)) if started else 0,
        "returncode": None if running else snapshot.get("returncode"),
        "progress": _read_progress(),
        "queue_remaining": 0,
        "queue_total": 1,
        "log_tail": _tail(log_path),
        "external": True,
        "pid": snapshot.get("pid"),
        "error": snapshot.get("error"),
        "summary": None if running else run_summary.read(),
        "source": "scheduled",
        "profiles": [slug],
        "summaries": summaries,
        "dismissed": bool(snapshot.get("dismissed")),
    }


def _status_unlocked() -> dict:
    """Statut courant sans acquérir le verrou (RUN_LOCK déjà détenu)."""
    if RUN["process"] is not None:
        return _status_locked()
    external = run_state.snapshot()
    if external:
        external_started = float(external.get("started_at") or 0)
        web_started = float(RUN["started_at"] or 0)
        if external.get("running") or not web_started or external_started > web_started:
            return _external_status(external)
    return _status_locked()


def run_status() -> dict:
    with RUN_LOCK:
        _finish_run_locked()
        return _status_unlocked()


def dismiss_run() -> dict:
    """Masque le panneau de collecte terminé sans perdre son journal."""
    with RUN_LOCK:
        if RUN["process"] is not None:
            raise RuntimeError("Une collecte est en cours : arrêtez-la d'abord.")
        external = run_state.snapshot()
        if external and external.get("running"):
            raise RuntimeError("Une collecte est en cours : arrêtez-la d'abord.")
        if RUN["started_at"] is None and external is None:
            return _status_unlocked()
        RUN["dismissed"] = True
        if external:
            run_state.set_dismissed(True)
        return _status_unlocked()


def show_run() -> dict:
    """Réaffiche le panneau de la dernière collecte terminée."""
    with RUN_LOCK:
        RUN["dismissed"] = False
        run_state.set_dismissed(False)
        return _status_unlocked()


def _ensure_collection_free() -> None:
    """Refuse un lancement manuel si une autre collecte tourne déjà."""
    holder = run_state.lock_holder()
    if holder:
        raise RuntimeError(
            "Une collecte est déjà en cours (profil "
            f"« {holder.get('profile')} », PID {holder.get('pid')}). "
            "Attendez sa fin avant de lancer une collecte."
        )


def _reset_manual_schedule(profiles_list: list[str]) -> None:
    """Recale le chrono des profils lancés manuellement.

    Ne bloque jamais la collecte : un échec est seulement journalisé.
    """
    try:
        ok, message = scheduling.reset_after_manual(profiles_list)
    except Exception:  # noqa: BLE001 - la collecte doit continuer
        logger.exception("Recalage de la planification impossible.")
        return
    if ok:
        logger.info("Planification : %s", message)
    else:
        logger.warning("Planification : %s", message)


def start_run(profile: str) -> dict:
    """Lance main.py --profile <profil> en arrière-plan.

    Le chrono du profil est remis à zéro : la prochaine exécution planifiée
    devient « maintenant + fréquence ».
    """
    slug = profiles.slugify(profile)
    if slug not in profiles.list_profiles():
        raise ValueError("Profil introuvable.")
    if not profiles.is_profile_enabled(slug):
        raise ValueError("Ce profil est inactif : activez-le avant de lancer une collecte.")

    with RUN_LOCK:
        _finish_run_locked()
        if RUN["process"] is not None:
            raise RuntimeError("Une collecte est déjà en cours.")
        _ensure_collection_free()

        RUN["queue"] = []
        RUN["queue_total"] = 1
        # Nouveau lot : on repart d'une ardoise vierge côté résumés.
        run_summary.clear_all()
        RUN["profiles"] = [slug]
        _spawn_run_locked(slug, append=False)
        status = _status_locked()

    _reset_manual_schedule([slug])
    return status


def start_run_all() -> dict:
    """Lance les profils actifs l'un après l'autre en arrière-plan.

    Le chrono de chaque profil du lot est remis à zéro (décalage de 10 min
    entre profils).
    """
    available = profiles.enabled_profiles()
    if not available:
        raise ValueError("Aucun profil actif à lancer.")

    with RUN_LOCK:
        _finish_run_locked()
        if RUN["process"] is not None:
            raise RuntimeError("Une collecte est déjà en cours.")
        _ensure_collection_free()

        first, *remaining = available
        RUN["queue"] = remaining
        RUN["queue_total"] = len(available)
        # Un résumé par profil : on vide l'historique du lot précédent.
        run_summary.clear_all()
        RUN["profiles"] = list(available)
        _spawn_run_locked(first, append=False)
        status = _status_locked()

    _reset_manual_schedule(list(available))
    return status


def stop_run() -> dict:
    """Arrête la collecte en cours (interface ou tâche planifiée)."""
    with RUN_LOCK:
        RUN["queue"] = []
        RUN["queue_total"] = 0
        process = RUN["process"]
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
        external = run_state.snapshot()
        if external and external.get("running"):
            pid = external.get("pid")
            run_state.terminate(pid)
            run_state.finish_pid(
                pid,
                returncode=-1,
                error="Collecte arrêtée depuis l'interface.",
            )
        _finish_run_locked()

    return run_status()


def current_settings() -> dict:
    """Réglages effectifs (settings.json par-dessus les valeurs par défaut)."""
    base = {
        "search": {
            "sites": list(config.SITES),
            "search_terms": list(config.SEARCH_TERMS),
            "location": config.LOCATION,
            "country_indeed": config.COUNTRY_INDEED,
            "distance_km": config.DISTANCE_KM,
            "reference_city": config.REFERENCE_CITY,
            "results_wanted": config.RESULTS_WANTED,
            "search_delay_seconds": config.SEARCH_DELAY_SECONDS,
            "hours_old": config.HOURS_OLD,
            "description_format": config.DESCRIPTION_FORMAT,
            "proxies": list(config.PROXIES),
            "verbose_jobspy": config.VERBOSE_JOBSPY,
            "distance_ignore_hybrid": config.DISTANCE_IGNORE_HYBRID,
            "geo_exclusions": list(config.GEO_EXCLUSIONS),
            "international": config.INTERNATIONAL,
        },
        "filters": {
            "title_keywords": list(filters.DEFAULT_TITLE_KEYWORDS),
            "description_keywords": list(filters.DEFAULT_DESCRIPTION_KEYWORDS),
            "reject_keywords": list(filters.DEFAULT_TITLE_REJECT_KEYWORDS),
            "description_reject_keywords": [],
            "whole_expressions": dict(filters.DEFAULT_WHOLE_EXPRESSIONS),
            "contract_types": list(filters.DEFAULT_CONTRACT_TYPES),
            "work_durations": list(filters.DEFAULT_WORK_DURATIONS),
            "remote_modes": list(filters.DEFAULT_REMOTE_MODES),
            "min_description_hits": filters.DEFAULT_MIN_DESCRIPTION_HITS,
        },
        "scoring": scoring.default_settings(),
        "discord": {
            "min_score": config.DISCORD_MIN_SCORE,
            "delay_seconds": config.DISCORD_DELAY_SECONDS,
            "description_max_chars": config.DISCORD_DESCRIPTION_MAX_CHARS,
            "webhook_url": _read_webhook(),
        },
        "schedule": {**scheduling.load(), "tasks": scheduling.tasks_status()},
        "apec_cookie": _read_apec_cookie(),
    }

    saved = config.load_settings()
    for section in ("search", "filters", "discord"):
        values = saved.get(section)
        if isinstance(values, dict):
            base[section].update(values)
    # Options « Expressions complètes uniquement » : un booléen enregistré
    # par une version antérieure vaut pour les quatre listes.
    base["filters"]["whole_expressions"] = filters.normalize_whole_expressions(
        base["filters"].get("whole_expressions")
    )
    # Le barème est normalisé (et l'éventuelle ancienne liste unique de malus
    # reprise dans les deux champs titre / description).
    base["scoring"] = scoring.normalize_settings(saved.get("scoring"))

    # Limite les exclusions aux zones reconnues et à trois cases cochées.
    base["search"]["geo_exclusions"] = config._as_geo_exclusions(
        base["search"].get("geo_exclusions")
    )
    return base


def _as_dict(value: object) -> dict:
    """Section du payload JSON (dict vide si absente ou de type invalide)."""
    return value if isinstance(value, dict) else {}


def _clean_strings(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _clean_keywords(value: object) -> list[str]:
    cleaned = [normalize_text(item) for item in _clean_strings(value)]
    return list(dict.fromkeys(item for item in cleaned if item))


def _payload_terms(payload: dict) -> list[str]:
    """Termes de recherche envoyés par l'interface (chaîne ou liste)."""
    raw_terms = payload.get("terms")
    if isinstance(raw_terms, str):
        terms = [line.strip() for line in raw_terms.splitlines()]
    elif isinstance(raw_terms, list):
        terms = [str(value).strip() for value in raw_terms]
    else:
        terms = []
    return [term for term in terms if term]


def _payload_whole_expressions(
    payload: dict, normalize: object, block_name: str
) -> dict[str, bool]:
    """Options « Expressions complètes uniquement » demandées par la page.

    La case de la page prime ; sans elle, le réglage enregistré du profil
    s'applique. `normalize` est `filters.normalize_whole_expressions` pour
    les mots-clés, `scoring.normalize_whole_expressions` pour le barème.
    """
    if "whole_expressions" in payload:
        return normalize(payload.get("whole_expressions"))  # type: ignore[operator]
    block = config.load_settings().get(block_name)
    raw = block.get("whole_expressions") if isinstance(block, dict) else None
    return normalize(raw)  # type: ignore[operator]


def merge_keywords(*groups: object) -> list[str]:
    """Fusionne des listes de mots-clés sans doublon, dans l'ordre reçu."""
    merged: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for value in _clean_strings(group):
            keyword = " ".join(normalize_text(value).split())
            if not keyword or keyword in seen:
                continue
            seen.add(keyword)
            merged.append(keyword)
    return merged


def keyword_suggestions(
    terms: list[str], whole_title: bool = False
) -> dict:
    """Mots-clés complémentaires, sans configuration : lexique + vos offres.

    Le lexique métier est livré avec le programme ; les offres sont celles
    déjà collectées par le profil actif (facultatives). Chaque origine a sa
    liste — « titre » (intitulés proches), « description » (outils, permis,
    certifications), « voisins » (métiers proches) et « offres » (vocabulaire
    appris dans les annonces) — et `sources` donne les effectifs affichés par
    l'interface.

    `whole_title` (« Expressions complètes uniquement » dans le titre) : les
    variantes de genre d'une expression restent des expressions complètes
    (« operateur drone » → « operatrice drone »).
    """
    related = lexicon.suggestions(terms, whole_expressions=whole_title)
    from_corpus = corpus_keywords.suggestions(terms)
    return {
        "titre": related["titre"],
        "description": related["description"],
        "voisins": related["voisins"],
        "offres": from_corpus,
        "sources": {
            "lexique": len(related["titre"]) + len(related["description"]),
            "voisins": len(related["voisins"]),
            "offres": len(from_corpus),
        },
    }


# Origines proposées par le générateur, dans l'ordre d'affichage. Seules les
# deux premières sont retenues d'office : les métiers proches et le vocabulaire
# des annonces élargissent le filtre, donc l'utilisateur les coche lui-même.
KEYWORD_GROUPS = (
    ("titre", "Intitulés proches"),
    ("description", "Outils, permis, certifications"),
    ("voisins", "Métiers proches (élargissent la recherche)"),
    ("offres", "Repérés dans vos offres (à vérifier)"),
)
SELECTED_KEYWORD_GROUPS = frozenset({"titre", "description"})

# Champ de mots-clés autorisés où s'ajoute une proposition : les intitulés (et
# les métiers proches) dans le titre, les outils, permis et le vocabulaire des
# annonces dans la description.
KEYWORD_GROUP_FIELDS = {
    "titre": "title",
    "voisins": "title",
    "description": "description",
    "offres": "description",
}
# Origines qui remplissent chaque champ, pour les options par champ.
KEYWORD_GROUPS_BY_FIELD = {
    field: tuple(key for key, value in KEYWORD_GROUP_FIELDS.items() if value == field)
    for field in ("title", "description")
}


def generate_keywords(
    terms: list[str],
    existing: object = None,
    existing_description: object = None,
    whole_title: bool = False,
    whole_description: bool = False,
) -> dict:
    """Mots-clés autorisés du profil : lexique métier + offres déjà vues.

    Aucun réglage, aucun appel réseau : le générateur s'appuie uniquement sur
    le lexique métier embarqué et sur les offres déjà collectées du profil.
    Renvoie {"keywords", "title_keywords", "description_keywords", "groups",
    "reject_keywords", "source", "warnings", "sources"} ; `keywords` est la
    fusion des deux listes, et chaque groupe de `groups` indique son champ
    d'accueil (`field` : « title » ou « description »), avec la sélection par
    défaut de chacune (`selected`).
    Les mots-clés déjà saisis (`existing` pour le titre, `existing_description`
    pour la description) sont toujours conservés : le générateur complète les
    listes, il ne les écrase pas.
    Seuls les mots-clés autorisés sont produits : « reject_keywords » reste
    toujours vide et les malus ne sont jamais touchés (listes manuelles).
    Lève ValueError quand aucune liste exploitable n'est produite.

    `whole_title` / `whole_description` (« Expressions complètes uniquement »
    dans ce champ) : une expression de plusieurs mots reste entière. Ses mots
    ne sont pas ajoutés séparément, une proposition qui n'est qu'un morceau
    d'un terme de recherche est écartée, et un mot-clé déjà saisi qui n'est
    qu'un morceau d'un terme de recherche est retiré de la liste : le terme
    est l'expression complète, le mot ne vaut pas seul.
    """
    related = keyword_suggestions(terms, whole_title=whole_title)
    local = scoring.generate_from_terms(
        terms, whole_title=whole_title, whole_description=whole_description
    )
    if whole_title or whole_description:
        reference = merge_keywords(terms)
        if whole_title:
            for key in KEYWORD_GROUPS_BY_FIELD["title"]:
                related[key] = [
                    keyword
                    for keyword in related[key]
                    if not lexicon.is_fragment(keyword, reference)
                ]
            existing = [
                keyword
                for keyword in merge_keywords(existing)
                if not lexicon.is_fragment(keyword, reference)
            ]
        if whole_description:
            for key in KEYWORD_GROUPS_BY_FIELD["description"]:
                related[key] = [
                    keyword
                    for keyword in related[key]
                    if not lexicon.is_fragment(keyword, reference)
                ]
            existing_description = [
                keyword
                for keyword in merge_keywords(existing_description)
                if not lexicon.is_fragment(keyword, reference)
            ]
    groups = [
        {
            "key": key,
            "label": label,
            "field": KEYWORD_GROUP_FIELDS.get(key, "title"),
            "selected": key in SELECTED_KEYWORD_GROUPS,
            "keywords": related[key],
        }
        for key, label in KEYWORD_GROUPS
        if related[key]
    ]
    title = merge_keywords(
        list(local["title_scores"]),
        *[
            group["keywords"]
            for group in groups
            if group["selected"] and group["field"] == "title"
        ],
        existing,
    )
    description = merge_keywords(
        list(local["description_scores"]),
        *[
            group["keywords"]
            for group in groups
            if group["selected"] and group["field"] == "description"
        ],
        existing_description,
    )
    keep = merge_keywords(title, description)
    if not keep:
        raise ValueError(
            "Les termes de recherche ne contiennent aucun mot exploitable "
            "pour les mots-clés."
        )
    return {
        "keywords": keep,
        "title_keywords": title,
        "description_keywords": description,
        "groups": groups,
        "reject_keywords": [],
        "source": "local",
        "warnings": [],
        "sources": related["sources"],
    }


def _clamp_int(value: object, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _clamp_float(value: object, default: float, minimum: float, maximum: float) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


# Champs du barème, tels que l'interface les envoie, avec leur libellé : sert
# à signaler la ligne fautive quand un bloc ne peut pas être lu.
SCORING_FIELD_LABELS = (
    ("title_scores", "Points dans le titre"),
    ("description_scores", "Points dans la description"),
    ("title_penalty_scores", "Malus dans le titre"),
    ("description_penalty_scores", "Malus dans la description"),
)


def save_settings(payload: dict) -> tuple[dict | None, list[str]]:
    """Valide et enregistre les réglages. Renvoie (réglages, erreurs)."""
    errors: list[str] = []
    search = _as_dict(payload.get("search"))
    filter_values = _as_dict(payload.get("filters"))
    scoring_values = _as_dict(payload.get("scoring"))
    discord = _as_dict(payload.get("discord"))
    schedule_block = _as_dict(payload.get("schedule"))

    # Une ligne de barème illisible était ignorée en silence : le bloc
    # concerné se vidait à l'enregistrement. On nomme la ligne fautive et
    # l'enregistrement est refusé, pour que la saisie ne soit jamais perdue.
    for key, label in SCORING_FIELD_LABELS:
        unreadable = scoring.invalid_score_lines(scoring_values.get(key))
        if not unreadable:
            continue
        errors.append(
            f"{label} : "
            + ", ".join(f"« {line} »" for line in unreadable)
            + " illisible(s) — une ligne par critère, au format "
            "« mot-clé: points » (exemple : vente: -20)."
        )

    schedule_values = scheduling.load()
    previous_interval = schedule_values["interval_hours"]
    if schedule_block:
        try:
            schedule_values = {
                **schedule_values,
                "interval_hours": scheduling.normalize_interval(
                    schedule_block.get("interval_hours")
                ),
            }
        except ValueError as exc:
            errors.append(str(exc))

    sites = [
        site for site in _clean_strings(search.get("sites")) if site in ALLOWED_SITES
    ]
    if not sites:
        errors.append("Sélectionnez au moins un site valide.")

    search_terms = _clean_strings(search.get("search_terms"))
    if not search_terms:
        errors.append("Ajoutez au moins un terme de recherche.")

    # Le menu des pays est le seul champ géographique de l'interface : son
    # libellé sert aussi de localisation (« France » par défaut). Un client
    # API peut n'envoyer que l'un des deux : le pays est déduit de la
    # localisation (« Berlin, Allemagne » -> germany) et, sans localisation,
    # le libellé du pays est repris (« germany » -> « Allemagne »).
    raw_country = str(search.get("country_indeed", "")).strip()
    country_indeed = ""
    if raw_country:
        country_indeed = config.normalize_indeed_country(raw_country)
        if not country_indeed:
            errors.append(
                "Pays pour Indeed non reconnu : indiquez un pays supporté par "
                "JobSpy (france, belgium, switzerland, uk, usa…)."
            )

    location = str(search.get("location", "")).strip()
    if not location and country_indeed:
        location = config.indeed_country_label(country_indeed)
    if not location:
        errors.append("La localisation est obligatoire.")
    if not country_indeed:
        country_indeed = config.indeed_country_for_location(location)

    geo_exclusions = [
        value
        for value in (
            item.lower() for item in _clean_strings(search.get("geo_exclusions"))
        )
        if value in config.GEO_EXCLUSIONS_VALUES
    ]
    geo_exclusions = list(dict.fromkeys(geo_exclusions))
    if len(geo_exclusions) > config.GEO_EXCLUSIONS_MAX:
        errors.append(
            "Cochez au maximum trois exclusions géographiques parmi "
            "« Ignorer les DOM TOM », « Ignorer France métropolitaine », "
            "« Ignorer la Corse » et « Ignorer international »."
        )

    title_keywords = _clean_keywords(filter_values.get("title_keywords"))

    contract_types = [
        value
        for value in _clean_strings(filter_values.get("contract_types"))
        if value.lower() in filters.CONTRACT_TYPES
    ]
    contract_types = [value.lower() for value in contract_types]
    if not contract_types:
        errors.append("Sélectionnez au moins un type de contrat.")

    work_durations = [
        value
        for value in _clean_strings(filter_values.get("work_durations"))
        if value.lower() in filters.WORK_DURATIONS
    ]
    work_durations = [value.lower() for value in work_durations]
    if not work_durations:
        errors.append("Sélectionnez au moins une durée (temps plein / partiel).")

    remote_modes = [
        value
        for value in _clean_strings(filter_values.get("remote_modes"))
        if value.lower() in filters.REMOTE_MODES
    ]
    remote_modes = [value.lower() for value in remote_modes]
    if not remote_modes:
        errors.append("Sélectionnez au moins un mode de télétravail.")

    webhook_url = str(discord.get("webhook_url", "")).strip()
    if webhook_url and not webhook_url.startswith(WEBHOOK_PREFIXES):
        errors.append("L'URL du webhook Discord est invalide.")

    # Cookie APEC : stocké dans data/apec_cookie.txt (jamais dans settings.json).
    # Le cookie est optionnel dans l'interface : si la clé n'est pas fournie,
    # le fichier existant est conservé pour le mode HTTP de secours.
    apec_cookie_provided = "apec_cookie" in payload
    apec_cookie = _read_apec_cookie()
    if apec_cookie_provided:
        apec_cookie = str(payload.get("apec_cookie") or "").strip()
        if len(apec_cookie) > 8000:
            errors.append("Le cookie APEC est trop long (8 000 caractères maximum).")

    if errors:
        return None, errors

    settings = {
        "search": {
            "sites": sites,
            "search_terms": search_terms,
            "location": location,
            "country_indeed": country_indeed,
            "distance_km": _clamp_int(
                search.get("distance_km"),
                50,
                config.DISTANCE_KM_MIN,
                config.DISTANCE_KM_MAX,
            ),
            "reference_city": str(search.get("reference_city", "")).strip()
            or config.REFERENCE_CITY,
            "results_wanted": _clamp_int(search.get("results_wanted"), 30, 1, 100),
            "search_delay_seconds": _clamp_float(
                search.get("search_delay_seconds"), 3.0, 0.0, 60.0
            ),
            "hours_old": _clamp_int(search.get("hours_old"), 168, 1, 720),
            "distance_ignore_hybrid": bool(
                search.get("distance_ignore_hybrid", False)
            ),
            "geo_exclusions": geo_exclusions,
            "international": bool(search.get("international", False)),
            "description_format": (
                search.get("description_format")
                if search.get("description_format") in {"markdown", "plain"}
                else "markdown"
            ),
            "proxies": _clean_strings(search.get("proxies")),
            "verbose_jobspy": _clamp_int(search.get("verbose_jobspy"), 1, 0, 2),
        },
        "filters": {
            "title_keywords": title_keywords,
            "description_keywords": _clean_keywords(
                filter_values.get("description_keywords")
            ),
            "reject_keywords": _clean_keywords(
                filter_values.get("reject_keywords")
            ),
            "description_reject_keywords": _clean_keywords(
                filter_values.get("description_reject_keywords")
            ),
            "whole_expressions": filters.normalize_whole_expressions(
                filter_values.get("whole_expressions")
            ),
            "contract_types": contract_types,
            "work_durations": work_durations,
            "remote_modes": remote_modes,
            "min_description_hits": _clamp_int(
                filter_values.get("min_description_hits"),
                filters.MIN_DESCRIPTION_HITS,
                1,
                10,
            ),
        },
        "scoring": scoring.normalize_settings(scoring_values),
        "discord": {
            "min_score": _clamp_int(discord.get("min_score"), 30, 0, 500),
            "delay_seconds": _clamp_float(
                discord.get("delay_seconds"), 2.0, 0.0, 60.0
            ),
            "description_max_chars": _clamp_int(
                discord.get("description_max_chars"), 800, 200, 3500
            ),
        },
        # Seule la fréquence est écrite dans le settings.json du profil ;
        # l'état des tâches et le nom du profil restent dans la réponse API.
        "schedule": {"interval_hours": schedule_values["interval_hours"]},
    }

    config.PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    temporary = config.SETTINGS_FILE.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(config.SETTINGS_FILE)

    if webhook_url:
        config.DISCORD_WEBHOOK_FILE.write_text(webhook_url + "\n", encoding="utf-8")
    elif config.DISCORD_WEBHOOK_FILE.exists():
        config.DISCORD_WEBHOOK_FILE.unlink()

    if apec_cookie_provided:
        if apec_cookie:
            config.APEC_COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
            config.APEC_COOKIE_FILE.write_text(apec_cookie + "\n", encoding="utf-8")
        elif config.APEC_COOKIE_FILE.exists():
            config.APEC_COOKIE_FILE.unlink()

    schedule_apply = None
    if schedule_block and profiles.is_profile_enabled(config.PROFILE_NAME):
        task_name = f"GalliJobs Search - {config.PROFILE_NAME}"
        task_state = scheduling.tasks_status(force=True)
        task_present = any(
            task.get("name") == task_name
            for task in (
                task_state.get("tasks", [])
                if isinstance(task_state.get("tasks"), list)
                else []
            )
        )
        if task_state.get("checked") and (
            schedule_values["interval_hours"] != previous_interval
            or not task_present
        ):
            ok, message, _ = scheduling.apply(schedule_values["interval_hours"])
            schedule_apply = {"ok": ok, "message": message}

    settings["discord"]["webhook_url"] = webhook_url
    settings["apec_cookie"] = apec_cookie
    if schedule_apply is not None:
        settings["schedule_apply"] = schedule_apply

    # Réponse API : la fréquence, le profil concerné et l'état réel des tâches
    # Windows (pour que le bandeau soit à jour dès l'enregistrement).
    settings["schedule"] = {
        **schedule_values,
        "tasks": scheduling.tasks_status(force=True),
    }

    return settings, []


# Adresses acceptées : 12 chiffres hexadécimaux, séparés par « - » ou « : ».
_MAC_PATTERN = re.compile(
    r"^(?:[0-9A-F]{12}|[0-9A-F]{2}(?:[-:][0-9A-F]{2}){5})$"
)
_IPV4_PATTERN = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


def _normalize_mac(value: str) -> str:
    """Adresse MAC réduite à ses 12 chiffres hexadécimaux (chaîne vide sinon).

    Accepte les écritures « 00-11-22-33-44-55 », « 00:11:22:33:44:55 » et
    « 001122334455 », afin de comparer directement l'adresse configurée du
    backoffice avec les sorties de getmac et d'arp.
    """
    text = value.strip().upper()
    if not _MAC_PATTERN.match(text):
        return ""
    return text.replace("-", "").replace(":", "")


def _parse_arp_table(output: str) -> dict[str, str]:
    """Associations IP -> MAC extraites d'une sortie de « arp -a ».

    Les en-têtes, les lignes d'interface et les adresses non IPv4 (multicast,
    diffusion) sont ignorés : seules comptent les entrées unicast.
    """
    table: dict[str, str] = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) < 2 or not _IPV4_PATTERN.match(parts[0]):
            continue
        mac = _normalize_mac(parts[1])
        if mac:
            table[parts[0]] = mac
    return table


def _run_console(command: list[str]) -> str:
    """Sortie texte d'une commande système (chaîne vide si elle échoue)."""
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout


def _local_macs() -> set[str]:
    """Adresses MAC des cartes réseau de la machine qui héberge l'interface."""
    macs: set[str] = set()
    # getmac /fo csv produit « "00-11-22-33-44-55","nom de la carte" ».
    for line in _run_console(["getmac", "/fo", "csv", "/nh"]).splitlines():
        mac = _normalize_mac(line.split(",")[0].strip('" '))
        if mac:
            macs.add(mac)
    return macs


def _remote_mac(address: str) -> str:
    """Adresse MAC d'un client distant, lue dans la table ARP (vide si absente).

    La table ARP ne connaît que le dernier saut : derrière un routeur ou un
    mandataire, la MAC lue est celle de la passerelle.
    """
    return _parse_arp_table(_run_console(["arp", "-a"])).get(address, "")


def _client_macs(address: str) -> set[str]:
    """Adresses MAC associées au client de l'interface (résultat mis en cache).

    Une requête en boucle locale vient de la machine qui héberge l'interface :
    ses propres cartes font foi, car 127.0.0.1 n'apparaît pas dans la table
    ARP. Une requête distante est résolue par cette table. Seules les
    résolutions réussies sont mises en cache.
    """
    cached = _MAC_CACHE.get(address)
    now = time.monotonic()
    if cached is not None and now - cached[0] < MAC_CACHE_TTL:
        return set(cached[1])

    if address in {"127.0.0.1", "::1"}:
        macs = _local_macs()
    else:
        mac = _remote_mac(address)
        macs = {mac} if mac else set()

    if macs:
        _MAC_CACHE[address] = (now, frozenset(macs))
    return macs


def backoffice_mac() -> str:
    """Adresse MAC autorisée pour le backoffice (chaîne vide = désactivé).

    Le client est identifié par sa MAC : cartes réseau locales pour une requête
    en boucle locale, table ARP pour une requête distante. C'est un verrou
    d'usage local, pas une authentification : un mandataire ou un empoisonnement
    ARP peut le contourner. La valeur est lue dans GALLIJOBS_BACKOFFICE_MAC puis,
    à défaut, dans data/backoffice_mac.txt : aucun identifiant d'appareil n'est
    versionné.
    """
    value = os.environ.get(BACKOFFICE_MAC_ENV, "").strip()
    if not value:
        try:
            value = (config.DATA_DIR / BACKOFFICE_MAC_FILE_NAME).read_text(
                encoding="utf-8"
            ).strip()
        except OSError:
            value = ""
    return _normalize_mac(value)


def backoffice_allowed(address: str) -> bool:
    """Vrai si le client est autorisé pour le backoffice.

    Le backoffice est désactivé tant qu'aucune machine n'est autorisée : la
    pastille n'apparaît pas et les routes /admin répondent 403. Pour l'activer
    sur la machine de production, renseignez son adresse MAC dans
    GALLIJOBS_BACKOFFICE_MAC ou data/backoffice_mac.txt.
    """
    expected = backoffice_mac()
    if not expected:
        return False
    return expected in _client_macs(address)


def drop_element(html: str, element_id: str) -> str:
    """Retire d'un document HTML l'élément portant cet identifiant.

    Sert à ne pas envoyer la pastille Backoffice aux clients dont l'adresse MAC
    n'est pas autorisée : le bouton n'existe alors pas dans la page.
    """
    pattern = re.compile(
        rf"[ \t]*<a\b[^>]*\bid=\"{re.escape(element_id)}\"[^>]*>.*?</a>[ \t]*\r?\n?",
        re.S,
    )
    return pattern.sub("", html)


class SettingsHandler(BaseHTTPRequestHandler):
    """Serveur HTTP minimal : page de réglages + API JSON."""

    server_version = "GalliJobsSearch/1.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        logger.info("%s - %s", self.address_string(), format % args)

    def _backoffice_access(self) -> bool:
        """Autorise l'accès si le client porte l'adresse MAC du backoffice.

        En cas de refus, la réponse 403 est envoyée et la méthode renvoie
        False : le backoffice a été demandé depuis une autre machine que celle
        déclarée, ou son adresse MAC n'a pas pu être résolue.
        """
        address = self.client_address[0]
        if backoffice_allowed(address):
            return True
        expected = backoffice_mac()
        if expected:
            logger.warning(
                "Backoffice refusé depuis %s : adresse MAC différente de %s.",
                address,
                expected,
            )
        else:
            logger.info(
                "Backoffice désactivé : aucune adresse MAC autorisée "
                "(GALLIJOBS_BACKOFFICE_MAC ou data/backoffice_mac.txt)."
            )
        self.send_error(
            HTTPStatus.FORBIDDEN,
            "Backoffice réservé à la machine autorisée",
        )
        return False

    def _send_json(self, payload: dict, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_static(
        self, filename: str, content_type: str, drop_id: str | None = None
    ) -> None:
        """Envoie un fichier de web/ ; drop_id retire l'élément correspondant."""
        path = WEB_DIR / filename
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Fichier introuvable")
            return
        if drop_id:
            html = path.read_text(encoding="utf-8")
            body = drop_element(html, drop_id).encode("utf-8")
        else:
            body = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_image(self, filename: str, content_type: str) -> None:
        path = IMG_DIR / filename
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Image introuvable")
            return
        body = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_download(self, path: Path, filename: str) -> None:
        """Télécharge un fichier de log sans le mettre en cache."""
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Journal introuvable")
            return
        body = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Content-Disposition", f'attachment; filename="{filename}"'
        )
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if path in BACKOFFICE_PATHS and not self._backoffice_access():
            return
        if path == "/api/settings":
            self._send_json(current_settings())
        elif path == "/api/status":
            self._send_json(status_payload())
        elif path == "/api/profiles":
            self._send_json(profiles_payload())
        elif path == "/api/profiles/export":
            query = parse_qs(urlsplit(self.path).query)
            selected = [
                name.strip()
                for name in query.get("names", [""])[0].split(",")
                if name.strip()
            ]
            if selected:
                bundles = [export_profile(name) for name in selected]
                found = [bundle for bundle in bundles if bundle is not None]
                if not found:
                    self._send_json(
                        {"errors": ["Aucun profil à exporter."]},
                        HTTPStatus.NOT_FOUND,
                    )
                    return
                logger.info("Export de %s profil(s).", len(found))
                self._send_json(
                    {
                        "format": PROFILES_BUNDLE_FORMAT,
                        "version": PROFILES_BUNDLE_VERSION,
                        "exported_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                        "profiles": found,
                    }
                )
                return
            bundle = export_profile(query.get("name", [""])[0])
            if bundle is None:
                self._send_json(
                    {"errors": ["Profil introuvable."]}, HTTPStatus.NOT_FOUND
                )
            else:
                self._send_json(bundle)
        elif path == "/api/activity":
            self._send_json(activity_payload())
        elif path == "/api/schedule":
            self._send_json(
                {"schedule": {**scheduling.load(), "tasks": scheduling.tasks_status()}}
            )
        elif path == "/api/countries":
            self._send_json({"countries": config.indeed_country_options()})
        elif path == "/api/run":
            self._send_json(run_status())
        elif path == "/api/debug":
            self._send_json(debug_log.status())
        elif path == "/api/update":
            payload = updater.status()
            payload["server_started"] = SERVER_STARTED_AT
            payload["server_started_age"] = round(time.time() - SERVER_STARTED_AT, 1)
            self._send_json(payload)
        elif path == "/api/ui":
            self._send_json(ui_theme.public_state())
        elif path == "/debug.log":
            # Journal jamais activé : le fichier n'existe pas encore, on le crée
            # pour que le téléchargement aboutisse du premier coup.
            debug_log.ensure_log()
            self._send_download(debug_log.LOG_FILE, "galliJobs-debug.log")
        elif path == "/favicon.ico":
            # Redirige les navigateurs qui demandent l'icône par défaut.
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/favicon.png")
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
        elif path in IMAGE_FILES:
            filename, content_type = IMAGE_FILES[path]
            self._send_image(filename, content_type)
        elif path in STATIC_FILES:
            filename, content_type = STATIC_FILES[path]
            # La pastille Backoffice n'est envoyée qu'à la machine autorisée.
            hidden = (
                "backoffice-link"
                if filename == "settings.html"
                and not backoffice_allowed(self.client_address[0])
                else None
            )
            self._send_static(filename, content_type, hidden)
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Page inconnue")

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if path in BACKOFFICE_POST_PATHS and not self._backoffice_access():
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 1_000_000:
            self._send_json({"errors": ["Requête invalide."]}, HTTPStatus.BAD_REQUEST)
            return

        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json({"errors": ["JSON invalide."]}, HTTPStatus.BAD_REQUEST)
            return

        if not isinstance(payload, dict):
            self._send_json(
                {"errors": ["Objet JSON attendu."]}, HTTPStatus.BAD_REQUEST
            )
            return

        if self.path == "/api/debug":
            enabled = payload.get("enabled") is True
            try:
                state = debug_log.save(enabled)
            except OSError as exc:
                self._send_json(
                    {"errors": [f"Journal de débogage : {exc}"]},
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                )
                return
            logger.info(
                "Journal de débogage : %s", "activé" if enabled else "désactivé"
            )
            # Le réglage s'applique tout de suite : inutile de redémarrer
            # l'interface pour voir arriver les lignes dans logs/debug.log.
            debug_log.apply_setting(enabled)
            if enabled:
                logger.info("Journal de débogage actif : %s", debug_log.LOG_FILE)
            self._send_json(state)
            return

        if self.path == "/api/debug/open":
            self._send_json(_open_debug_journal())
            return

        if self.path == "/api/update":
            action = str(payload.get("action") or "status").strip().lower()
            try:
                if action == "apply":
                    result = updater.apply()
                elif action == "check":
                    result = updater.check(force=True)
                elif action == "snooze":
                    result = updater.snooze()
                else:
                    self._send_json(
                        {"errors": ["Action de mise à jour inconnue."]},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
            except ValueError as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.BAD_REQUEST)
                return
            except updater.UpdaterError as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.CONFLICT)
                return
            logger.info("Mise à jour : action %s.", action)
            self._send_json(result)
            return

        if self.path == "/api/ui":
            try:
                state = ui_theme.save(
                    colors=payload.get("colors"),
                    colors_light=payload.get("colors_light"),
                    texts=payload.get("texts"),
                )
            except ValueError as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.BAD_REQUEST)
                return
            except OSError as exc:
                self._send_json(
                    {"errors": [f"Personnalisation non enregistrée : {exc}"]},
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                )
                return
            logger.info(
                "Personnalisation enregistrée : %s couleur(s) sombres, "
                "%s claires, %s texte(s)",
                len(state["colors"]),
                len(state["colors_light"]),
                len(state["texts"]),
            )
            self._send_json(state)
            return

        if self.path == "/api/ui/reset":
            try:
                state = ui_theme.reset()
            except OSError as exc:
                self._send_json(
                    {"errors": [f"Personnalisation non réinitialisée : {exc}"]},
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                )
                return
            logger.info("Personnalisation réinitialisée")
            self._send_json(state)
            return

        if self.path == "/api/run/all":
            try:
                status = start_run_all()
            except ValueError as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.BAD_REQUEST)
                return
            except (RuntimeError, OSError) as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.CONFLICT)
                return
            logger.info("Collecte lancée pour tous les profils.")
            self._send_json(status)
            return

        if self.path == "/api/run":
            profile = str(payload.get("profile") or STATE["profile"]).strip()
            try:
                status = start_run(profile)
            except ValueError as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.BAD_REQUEST)
                return
            except (RuntimeError, OSError) as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.CONFLICT)
                return
            logger.info("Collecte lancée : %s (Discord: oui)", profile)
            self._send_json(status)
            return

        if self.path == "/api/run/stop":
            status = stop_run()
            logger.info("Collecte arrêtée à la demande.")
            self._send_json(status)
            return

        if self.path == "/api/run/dismiss":
            try:
                status = dismiss_run()
            except RuntimeError as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.CONFLICT)
                return
            logger.info("Panneau d'activité masqué.")
            self._send_json(status)
            return

        if self.path == "/api/run/show":
            status = show_run()
            logger.info("Panneau d'activité réaffiché.")
            self._send_json(status)
            return

        if self.path == "/api/profiles/select":
            slug = profiles.slugify(str(payload.get("name", "")))
            if slug not in profiles.list_profiles():
                self._send_json(
                    {"errors": ["Profil introuvable."]}, HTTPStatus.BAD_REQUEST
                )
                return
            _apply_profile(slug)
            self._send_json(
                {
                    "profiles": profiles_payload(),
                    "settings": current_settings(),
                    "status": status_payload(),
                }
            )
            return

        if self.path == "/api/profiles/favorite":
            name = profiles.slugify(str(payload.get("name", "")))
            if name not in profiles.list_profiles():
                self._send_json(
                    {"errors": ["Profil introuvable."]}, HTTPStatus.BAD_REQUEST
                )
                return
            favorite = payload.get("favorite")
            if not isinstance(favorite, bool):
                self._send_json(
                    {"errors": ["État favori invalide."]}, HTTPStatus.BAD_REQUEST
                )
                return
            try:
                profiles.set_profile_favorite(name, favorite)
            except (ValueError, OSError) as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.BAD_REQUEST)
                return
            logger.info(
                "Profil %s : %s",
                name,
                "ajouté aux favoris" if favorite else "retiré des favoris",
            )
            self._send_json(
                {
                    "profiles": profiles_payload(),
                    "message": (
                        f"Profil « {name} » ajouté aux favoris."
                        if favorite
                        else f"Profil « {name} » retiré des favoris."
                    ),
                }
            )
            return

        if self.path == "/api/profiles/enabled":
            name = profiles.slugify(str(payload.get("name", "")))
            if name not in profiles.list_profiles():
                self._send_json(
                    {"errors": ["Profil introuvable."]}, HTTPStatus.BAD_REQUEST
                )
                return
            enabled = payload.get("enabled")
            if not isinstance(enabled, bool):
                self._send_json(
                    {"errors": ["État du profil invalide."]}, HTTPStatus.BAD_REQUEST
                )
                return
            if not enabled:
                process = RUN.get("process")
                if process is not None and RUN.get("profile") == name:
                    self._send_json(
                        {
                            "errors": [
                                "Une collecte est en cours pour ce profil : "
                                "attendez la fin avant de le désactiver."
                            ]
                        },
                        HTTPStatus.CONFLICT,
                    )
                    return
                task_ok, task_message = scheduling.remove_profile_task(name)
                if not task_ok:
                    self._send_json(
                        {"errors": [task_message]},
                        HTTPStatus.INTERNAL_SERVER_ERROR,
                    )
                    return
            else:
                task_ok, task_message = True, "Aucune tâche recréée automatiquement."
            try:
                profiles.set_profile_enabled(name, enabled)
            except (ValueError, OSError) as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.BAD_REQUEST)
                return
            logger.info(
                "Profil %s : %s", name, "activé" if enabled else "désactivé"
            )
            message = (
                f"Profil « {name} » activé. Appliquez la fréquence pour "
                "recréer sa tâche planifiée."
                if enabled
                else f"Profil « {name} » désactivé ; sa tâche planifiée a été supprimée."
            )
            self._send_json(
                {
                    "profiles": profiles_payload(),
                    "message": message,
                    "task_ok": task_ok,
                    "task_message": task_message,
                }
            )
            return

        if self.path == "/api/profiles/create":
            name = str(payload.get("name", "")).strip()
            copy_value = payload.get("copy_from")
            copy_from = str(copy_value).strip() if copy_value else ""
            if not copy_from or copy_from.lower() in {"none", "null"}:
                copy_from = None
            try:
                slug = profiles.create_profile(name, copy_from)
            except (ValueError, OSError) as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.BAD_REQUEST)
                return
            _apply_profile(slug)
            logger.info("Profil créé : %s", slug)
            self._send_json(
                {
                    "profiles": profiles_payload(),
                    "settings": current_settings(),
                    "status": status_payload(),
                }
            )
            return

        if self.path == "/api/profiles/import":
            created, errors = import_profiles(payload)
            if not created:
                self._send_json(
                    {"errors": errors or ["Import impossible."]},
                    HTTPStatus.BAD_REQUEST,
                )
                return
            _apply_profile(created[-1])
            logger.info("Profil(s) importe(s) : %s", ", ".join(created))
            if len(created) == 1:
                message = f"Profil « {created[0]} » importé."
            else:
                message = f"{len(created)} profils importés : {', '.join(created)}."
            if errors:
                message += " " + " ".join(errors)
            self._send_json(
                {
                    "profiles": profiles_payload(),
                    "settings": current_settings(),
                    "status": status_payload(),
                    "message": message,
                }
            )
            return

        if self.path == "/api/profiles/delete":
            if payload.get("confirm") is not True:
                self._send_json(
                    {"errors": ["Confirmation requise."]}, HTTPStatus.BAD_REQUEST
                )
                return
            try:
                profiles.delete_profile(str(payload.get("name", "")))
            except (ValueError, OSError) as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.BAD_REQUEST)
                return
            available = profiles.list_profiles()
            if STATE["profile"] not in available:
                _apply_profile(available[0])
            logger.info("Profil supprimé (déplacé dans .trash).")
            self._send_json(
                {
                    "profiles": profiles_payload(),
                    "settings": current_settings(),
                    "status": status_payload(),
                }
            )
            return

        if self.path == "/api/profiles/rename":
            if RUN["process"] is not None or RUN.get("queue"):
                self._send_json(
                    {"errors": ["Collecte en cours : arrête-la avant de renommer."]},
                    HTTPStatus.CONFLICT,
                )
                return
            try:
                result = profiles.rename_profile(
                    str(payload.get("name", "")),
                    str(payload.get("new_name", "")),
                )
            except (ValueError, OSError) as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.BAD_REQUEST)
                return

            task_ok, task_message = True, ""
            if result["bat"]:
                task_ok, task_message = scheduling.rename_task(
                    result["old"], result["new"], result["bat"]
                )

            if result["old"] == STATE["profile"]:
                _apply_profile(result["new"])

            logger.info(
                "Profil renommé : %s -> %s (script %s, journal %s)",
                result["old"],
                result["new"],
                result["bat"] or "absent",
                "renommé" if result["log"] else "inchangé",
            )
            message = f"Profil « {result['old']} » renommé en « {result['new']} »."
            if task_message:
                message += " " + task_message
            self._send_json(
                {
                    "profiles": profiles_payload(),
                    "settings": current_settings(),
                    "status": status_payload(),
                    "message": message,
                    "task_ok": task_ok,
                }
            )
            return

        if self.path == "/api/restart":
            if RUN["process"] is not None or RUN.get("queue"):
                self._send_json(
                    {
                        "errors": [
                            "Collecte en cours : attendez la fin avant de "
                            "redémarrer le serveur."
                        ]
                    },
                    HTTPStatus.CONFLICT,
                )
                return
            logger.info("Redémarrage du serveur demandé depuis l'interface.")
            self._send_json(
                {"ok": True, "message": "Le serveur redémarre, la page va se reconnecter…"}
            )
            threading.Timer(0.5, _restart_process).start()
            return

        if self.path == "/api/server/stop":
            if RUN["process"] is not None or RUN.get("queue"):
                self._send_json(
                    {
                        "errors": [
                            "Une collecte est en cours : arrêtez-la avant d'arrêter le serveur."
                        ]
                    },
                    HTTPStatus.CONFLICT,
                )
                return
            external = run_state.snapshot()
            if external and external.get("running"):
                self._send_json(
                    {
                        "errors": [
                            "Une collecte planifiée est en cours : arrêtez-la avant "
                            "d'arrêter le serveur."
                        ]
                    },
                    HTTPStatus.CONFLICT,
                )
                return
            if CONTROL_SERVER is None:
                self._send_json(
                    {
                        "errors": [
                            "Le service local de redémarrage est indisponible : "
                            "le serveur ne peut pas être arrêté depuis la page."
                        ]
                    },
                    HTTPStatus.CONFLICT,
                )
                return
            global CONTROL_KEEPALIVE
            CONTROL_KEEPALIVE = True
            logger.info("Arrêt du serveur demandé depuis l'interface.")
            self._send_json(
                {
                    "ok": True,
                    "message": "Le serveur est arrêté. Utilisez « Démarrer le serveur » pour le relancer.",
                }
            )
            threading.Timer(0.4, stop_http_server).start()
            return

        if self.path == "/api/keywords/generate":
            terms = _payload_terms(payload)
            if not terms:
                self._send_json(
                    {
                        "errors": [
                            (
                                "Renseignez d'abord les termes de recherche : le "
                                "générateur s'appuie dessus pour travailler."
                            )
                        ]
                    },
                    HTTPStatus.BAD_REQUEST,
                )
                return
            try:
                options = _payload_whole_expressions(
                    payload, filters.normalize_whole_expressions, "filters"
                )
                result = generate_keywords(
                    terms,
                    existing=payload.get("current_keywords"),
                    existing_description=payload.get(
                        "current_description_keywords"
                    ),
                    whole_title=options["title_keywords"],
                    whole_description=options["description_keywords"],
                )
            except ValueError as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.BAD_REQUEST)
                return
            logger.info(
                "Mots-clés générés (%s) depuis %s terme(s) : %s autorisé(s) "
                "(lexique : %s, offres : %s).",
                result["source"],
                len(terms),
                len(result["keywords"]),
                result["sources"]["lexique"],
                result["sources"]["offres"],
            )
            self._send_json(result)
            return

        if self.path == "/api/scoring/generate":
            terms = _payload_terms(payload)
            if not terms:
                self._send_json(
                    {
                        "errors": [
                            (
                                "Renseignez d'abord les termes de recherche : le "
                                "générateur s'appuie dessus pour travailler."
                            )
                        ]
                    },
                    HTTPStatus.BAD_REQUEST,
                )
                return
            options = _payload_whole_expressions(
                payload, scoring.normalize_whole_expressions, "scoring"
            )
            related = keyword_suggestions(
                terms, whole_title=options["title_scores"]
            )
            generated = scoring.generate_from_terms(
                terms,
                # Le vocabulaire des annonces reste un appoint au barème :
                # il ne prend jamais la place des termes saisis.
                extra_title=merge_keywords(related["titre"], related["offres"]),
                extra_description=related["description"],
                whole_title=options["title_scores"],
                whole_description=options["description_scores"],
            )
            if not generated["title_scores"]:
                self._send_json(
                    {
                        "errors": [
                            (
                                "Les termes de recherche ne contiennent aucun mot "
                                "exploitable pour le scoring."
                            )
                        ]
                    },
                    HTTPStatus.BAD_REQUEST,
                )
                return
            logger.info(
                "Scoring généré depuis %s terme(s) : %s mot(s)-clé(s) titre, "
                "%s en description (lexique : %s, offres : %s).",
                len(terms),
                len(generated["title_scores"]),
                len(generated["description_scores"]),
                related["sources"]["lexique"],
                related["sources"]["offres"],
            )
            self._send_json({"scoring": generated, "sources": related["sources"]})
            return

        if self.path == "/api/discord-test":
            success = discord_sender.send_test_message()
            message = (
                "Message de test envoyé sur Discord."
                if success
                else "Échec : vérifiez l'URL du webhook Discord du profil."
            )
            logger.info("Test Discord : %s", "OK" if success else "échec")
            self._send_json({"ok": success, "message": message})
            return

        if self.path == "/api/schedule":
            schedule_section = payload.get("schedule")
            block = schedule_section if isinstance(schedule_section, dict) else payload
            try:
                # Filet de sécurité : le script de collecte est créé avec le
                # profil, mais on le recrée s'il a été supprimé à la main.
                profiles.ensure_collect_bat(config.PROFILE_NAME)
                ok, message, schedule = scheduling.apply(block.get("interval_hours"))
            except (ValueError, OSError) as exc:
                self._send_json({"errors": [str(exc)]}, HTTPStatus.BAD_REQUEST)
                return
            # Relit les tâches réellement enregistrées (sans cache) pour que
            # le bandeau affiche tout de suite la bonne prochaine exécution.
            tasks = scheduling.tasks_status(force=True)
            task = scheduling.profile_task(tasks)
            if ok and task is None:
                ok = False
                message = (
                    f"Aucune tâche créée pour « {config.PROFILE_NAME} » : vérifiez "
                    "le journal et le Planificateur de tâches Windows."
                )
            elif ok and task:
                next_run = str(task.get("next_run") or "")
                if "T" in next_run:
                    time_label = next_run.split("T", 1)[1][:5].replace(":", "h")
                    message = (
                        f"Tâche de « {config.PROFILE_NAME} » reprogrammée "
                        f"({schedule['interval_hours']} h). Prochaine exécution "
                        f"à {time_label}."
                    )
            schedule["tasks"] = tasks
            logger.info("Planification : %s", message)
            self._send_json(
                {"ok": ok, "message": message, "schedule": schedule}
            )
            return

        if self.path == "/api/settings":
            settings, errors = save_settings(payload)
            if errors:
                self._send_json({"errors": errors}, HTTPStatus.BAD_REQUEST)
                return
            logger.info("Réglages enregistrés dans %s", config.SETTINGS_FILE)
            self._send_json({"settings": settings})
            return
        if self.path == "/api/activity/clear":
            if payload.get("confirm") is not True:
                self._send_json(
                    {"errors": ["Confirmation requise."]}, HTTPStatus.BAD_REQUEST
                )
                return
            deleted = activity.clear(STATE["profile"])
            logger.info(
                "Journal d'activité effacé pour le profil %s (%s entrée(s)).",
                STATE["profile"],
                deleted,
            )
            self._send_json(
                {"deleted": deleted, "activity": activity_payload()}
            )
            return
        if self.path == "/api/activity/clear/all":
            if payload.get("confirm") is not True:
                self._send_json(
                    {"errors": ["Confirmation requise."]}, HTTPStatus.BAD_REQUEST
                )
                return
            deleted, profile_count = activity.clear_all()
            logger.info(
                "Journaux d'activité effacés pour tous les profils "
                "(%s entrée(s), %s profil(s)).",
                deleted,
                profile_count,
            )
            self._send_json(
                {
                    "deleted": deleted,
                    "profiles": profile_count,
                    "activity": activity_payload(),
                }
            )
            return
        if self.path == "/api/reset-seen/all":
            if payload.get("confirm") is not True:
                self._send_json(
                    {"errors": ["Confirmation requise."]}, HTTPStatus.BAD_REQUEST
                )
                return
            deleted, profile_count = reset_all_seen()
            logger.info(
                "Historique supprimé pour tous les profils (%s offre(s), %s profil(s)).",
                deleted,
                profile_count,
            )
            self._send_json(
                {
                    "deleted": deleted,
                    "profiles": profile_count,
                    "status": status_payload(),
                }
            )
            return

        if self.path == "/api/reset-seen":
            if payload.get("confirm") is not True:
                self._send_json(
                    {"errors": ["Confirmation requise."]}, HTTPStatus.BAD_REQUEST
                )
                return
            count = reset_seen()
            logger.info("Historique supprimé (%s offre(s)).", count)
            self._send_json({"deleted": count, "status": status_payload()})
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Action inconnue")


def _start_http_server_from_control() -> tuple[HTTPStatus, dict]:
    """Redémarre le serveur d'interface depuis le contrôle local."""
    if SERVER is not None:
        return HTTPStatus.OK, {
            "ok": True,
            "message": "Le serveur est déjà démarré.",
            "already_running": True,
        }
    try:
        server = start_server(SERVER_HOST, SERVER_PORT)
    except OSError as exc:
        logger.exception("Impossible de démarrer le serveur depuis le contrôle local.")
        return HTTPStatus.INTERNAL_SERVER_ERROR, {
            "errors": [f"Le serveur n'a pas pu démarrer : {exc}"]
        }

    threading.Thread(
        target=server.serve_forever, name="webapp-http", daemon=True
    ).start()
    logger.info("Serveur d'interface redémarré depuis le contrôle local.")
    return HTTPStatus.OK, {
        "ok": True,
        "message": "Le serveur démarre.",
    }


class ControlHandler(BaseHTTPRequestHandler):
    """Petit serveur local qui permet de redémarrer l'interface après son arrêt.

    Il n'expose que ``/api/server/start`` et reste actif lorsque le serveur
    principal est arrêté, afin que la page déjà ouverte puisse le relancer.
    """

    server_version = "GalliJobsSearchControl/1.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        logger.info("Contrôle - %s - %s", self.address_string(), format % args)

    def _send_json(self, payload: dict, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header(
            "Access-Control-Allow-Headers", "Cache-Control, Pragma, Content-Type"
        )
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header(
            "Access-Control-Allow-Headers", "Cache-Control, Pragma, Content-Type"
        )
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        if urlsplit(self.path).path == "/api/server/start":
            status, payload = _start_http_server_from_control()
            self._send_json(payload, status)
            return
        self._send_json({"errors": ["Action inconnue."]}, HTTPStatus.NOT_FOUND)


def _restart_process() -> None:
    """Relance l'interface dans un nouveau processus, puis quitte le processus courant.

    En mode icône (lancé par tray_app.py), on relance tray_app.py avec le même
    interpréteur (pythonw pour rester sans fenêtre). En mode console, le
    nouveau processus hérite de la console (la fenêtre reste ouverte) et garde
    le profil actif via JOBSPY_PROFILE. On ajoute --no-browser : la page déjà
    ouverte se reconnecte toute seule, inutile d'ouvrir un onglet.
    """
    tray_mode = os.environ.get("GALLIJOBS_TRAY") == "1"
    if tray_mode:
        interpreter = sys.executable
        pythonw = Path(interpreter).with_name("pythonw.exe")
        if pythonw.is_file():
            interpreter = str(pythonw)
        command = [interpreter, str(BASE_DIR / "tray_app.py")]
    else:
        command = [sys.executable, *sys.argv]
        if "--no-browser" not in command:
            command.append("--no-browser")

    environment = {**os.environ, "JOBSPY_PROFILE": STATE["profile"]}
    environment["GALLIJOBS_TRAY"] = "1" if tray_mode else "0"
    # En mode icône (aucune console), le nouveau serveur ne doit pas en ouvrir
    # une ; en mode console, la fenêtre d'origine est conservée.
    flags = CREATE_NO_WINDOW if tray_mode else 0
    try:
        subprocess.Popen(command, cwd=BASE_DIR, env=environment, creationflags=flags)
    except OSError:
        logger.exception("Impossible de relancer le serveur.")
        return
    os._exit(0)


def _start_control_server() -> None:
    """Démarre le contrôle local qui permet de relancer l'interface."""
    global CONTROL_SERVER

    if CONTROL_SERVER is not None:
        return

    last_error: OSError | None = None
    for _ in range(20):
        try:
            CONTROL_SERVER = ThreadingHTTPServer(
                ("127.0.0.1", CONTROL_PORT), ControlHandler
            )
            break
        except OSError as exc:
            last_error = exc
            time.sleep(0.25)

    if CONTROL_SERVER is None:
        logger.warning(
            "Contrôle local indisponible sur le port %s (%s) ; l'arrêt/démarrage "
            "depuis l'interface sera désactivé.",
            CONTROL_PORT,
            last_error,
        )
        return

    threading.Thread(
        target=CONTROL_SERVER.serve_forever,
        name="webapp-control",
        daemon=False,
    ).start()
    logger.info("Contrôle local prêt sur http://127.0.0.1:%s/", CONTROL_PORT)


def _stop_control_server() -> None:
    global CONTROL_SERVER

    server = CONTROL_SERVER
    CONTROL_SERVER = None
    if server is None:
        return
    try:
        server.shutdown()
    finally:
        server.server_close()


def stop_http_server() -> None:
    """Arrête uniquement le serveur d'interface, sans couper le contrôle local."""
    global SERVER

    server = SERVER
    SERVER = None
    if server is None:
        return
    try:
        server.shutdown()
    finally:
        server.server_close()


def _start_update_watcher() -> None:
    """Vérifie les mises à jour tant que l'interface tourne.

    La boucle s'arrête d'elle-même quand le serveur est arrêté depuis la page
    (``SERVER`` vaut alors ``None``). Elle ne fait que rafraîchir la version
    proposée : l'installation reste un clic de l'utilisateur.
    """
    global UPDATE_THREAD

    if UPDATE_THREAD is not None and UPDATE_THREAD.is_alive():
        return
    UPDATE_THREAD = threading.Thread(
        target=updater.check_loop,
        kwargs={"active": lambda: SERVER is not None},
        name="webapp-updater",
        daemon=True,
    )
    UPDATE_THREAD.start()


def start_server(host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    """Prépare l'état puis crée le serveur HTTP (sans lancer serve_forever)."""
    global SERVER, SERVER_HOST, SERVER_PORT

    _ensure_ready()
    # Un marqueur d'installation présent au démarrage est périmé (l'interface
    # tourne, donc aucun script ne s'exécute) : sans cela, une mise à jour
    # terminée resterait affichée « en cours ».
    updater.clear_apply()
    global SERVER_STARTED_AT
    SERVER_STARTED_AT = time.time()
    logger.info("Profil actif : %s", STATE["profile"])
    # Les erreurs de l'interface (lancement, réglages…) rejoignent le journal
    # du profil actif, comme celles du pipeline.
    activity.attach_logger()

    last_error: OSError | None = None
    # Le port peut rester occupé quelques instants pendant un redémarrage :
    # on réessaie avant de déclarer l'échec.
    for _ in range(20):
        try:
            SERVER = ThreadingHTTPServer((host, port), SettingsHandler)
            SERVER_HOST = host
            SERVER_PORT = port
            _start_control_server()
            _start_update_watcher()
            return SERVER
        except OSError as exc:
            last_error = exc
            time.sleep(0.25)
    raise OSError(f"Port {port} indisponible : {last_error}")


def stop_server() -> None:
    """Arrête le serveur d'interface et le contrôle local (arrêt complet)."""
    stop_http_server()
    _stop_control_server()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Interface web locale des réglages GalliJobs Search."
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # Journal permanent, actif aussi en mode console (webapp.py).
    dev_log.setup()

    try:
        server = start_server(args.host, args.port)
    except OSError as exc:
        raise SystemExit(str(exc)) from exc

    url = f"http://{args.host}:{args.port}/"
    print(f"Interface de réglages : {url}  (Ctrl+C pour arrêter)")
    print("Les modifications seront appliquées au prochain lancement de main.py.")

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt de l'interface.")
    finally:
        server.server_close()
        if not CONTROL_KEEPALIVE:
            _stop_control_server()


if __name__ == "__main__":
    main()

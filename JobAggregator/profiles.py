"""profiles.py — profils de recherche (un par métier).

Chaque profil possède son dossier data/profiles/<profil>/ avec :
    settings.json, jobs_raw.csv, jobs_deduped.csv, jobs_filtered.csv,
    jobs_seen.json, discord_webhook.txt, plus son script
    Collecte_<profil>.bat à la racine (créé automatiquement).

Au premier lancement d'une installation neuve, le profil d'exemple livré
dans profile_templates/exemple/ est copié vers data/profiles/exemple/. Les
profils personnels restent dans data/ (non versionné).
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import unicodedata
from datetime import datetime
from pathlib import Path

import config

logger = logging.getLogger(__name__)

PROFILE_STATE_FILE = "profile_state.json"

# Les favoris sont relus puis réécrits par l'interface (serveur multithread) :
# ce verrou évite qu'une lecture-modification-écriture simultanée perde une
# mise à jour (clic rapide, deux onglets ouverts).
_FAVORITES_LOCK = threading.RLock()

# Profil d'exemple livré avec le programme. Il est copié depuis
# profile_templates/ lors du premier démarrage d'une installation neuve.
EXAMPLE_PROFILE = "exemple"

# Marqueur posé dans data/ après la première initialisation : il évite de
# recréer l'exemple si l'utilisateur supprime tous ses profils.
PROFILES_MARKER = ".profiles_initialized"


def slugify(name: str) -> str:
    """'Commercial & Vente' -> 'commercial-vente'."""
    text = unicodedata.normalize("NFKD", str(name))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def profile_dir(name: str) -> Path:
    return config.PROFILES_DIR / slugify(name)


def list_profiles() -> list[str]:
    """Profils existants (dossiers, hors .trash)."""
    if not config.PROFILES_DIR.exists():
        return []
    return sorted(
        path.name
        for path in config.PROFILES_DIR.iterdir()
        if path.is_dir() and not path.name.startswith(".")
    )


def _profile_creation_time(path: Path) -> float:
    """Date de création d'un profil (nom du dossier comme repli)."""
    try:
        stat = path.stat()
    except OSError:
        return float("inf")
    return float(getattr(stat, "st_birthtime", stat.st_ctime))


def _default_favorite_profiles(limit: int = 4) -> list[str]:
    """Premiers profils créés, utilisés pour initialiser les favoris."""
    if not config.PROFILES_DIR.exists():
        return []
    paths = [
        path
        for path in config.PROFILES_DIR.iterdir()
        if path.is_dir() and not path.name.startswith(".")
    ]
    paths.sort(key=lambda path: (_profile_creation_time(path), path.name))
    return [path.name for path in paths[:max(0, limit)]]


def _read_favorite_profiles() -> list[str] | None:
    """Liste enregistrée, ou None si le fichier est absent ou illisible.

    Un fichier présent mais illisible (verrou antivirus, JSON incomplet) ne
    doit jamais être écrasé : l'appelant le distingue avec ``path.exists()``.
    """
    path = config.FAVORITE_PROFILES_FILE
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Favoris illisibles (%s) : fichier conservé.", exc)
        return None
    if not isinstance(data, list):
        logger.warning("Favoris illisibles (format inattendu) : fichier conservé.")
        return None
    return list(
        dict.fromkeys(
            slugify(item) for item in data if slugify(str(item))
        )
    )


def _write_favorite_profiles(slugs: list[str]) -> None:
    """Enregistre la liste des favoris (hors settings.json)."""
    path = config.FAVORITE_PROFILES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    # Nom temporaire propre au processus : deux serveurs locaux ne se marchent
    # pas dessus pendant le remplacement atomique.
    temporary = path.with_suffix(f".json.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(slugs, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def favorite_profiles(limit: int = 6) -> list[str]:
    """Profils favoris, initialisés avec les quatre premiers créés.

    Les valeurs par défaut ne sont enregistrées que si le fichier n'existe pas
    encore : une lecture impossible n'écrase jamais les favoris existants.
    """
    available = set(list_profiles())
    path = config.FAVORITE_PROFILES_FILE
    with _FAVORITES_LOCK:
        saved = _read_favorite_profiles()
        if saved is None:
            defaults = _default_favorite_profiles(4)
            if not path.exists() and defaults:
                try:
                    _write_favorite_profiles(defaults)
                    logger.info("Favoris initialisés : %s", ", ".join(defaults))
                except OSError:
                    logger.warning(
                        "Favoris non enregistrés dans %s",
                        config.FAVORITE_PROFILES_FILE,
                    )
            saved = defaults
    return [slug for slug in saved if slug in available][:max(0, limit)]


def set_profile_favorite(name: str, favorite: bool) -> list[str]:
    """Ajoute ou retire un profil des favoris (six maximum).

    Le fichier conserve les profils momentanément indisponibles : seule
    l'affichage filtre sur les profils existants. Sans cela, une lecture
    pendant un renommage ferait perdre des favoris. Un fichier illisible est
    signalé et laissé intact plutôt que remplacé par les valeurs par défaut.
    """
    slug = slugify(name)
    path = config.FAVORITE_PROFILES_FILE
    with _FAVORITES_LOCK:
        if slug not in list_profiles():
            raise ValueError("Profil introuvable.")
        saved = _read_favorite_profiles()
        if saved is None:
            if path.exists():
                raise ValueError(
                    "Favoris illisibles : le fichier "
                    "data/favorite_profiles.json est conservé ; réessayez ou "
                    "corrigez-le."
                )
            saved = _default_favorite_profiles(4)
        current = list(dict.fromkeys(saved))
        if favorite:
            if slug not in current:
                if len(current) >= 6:
                    available = set(list_profiles())
                    current = [item for item in current if item in available]
                if len(current) >= 6:
                    raise ValueError("Six profils favoris maximum.")
                current.append(slug)
        else:
            current = [item for item in current if item != slug]
        _write_favorite_profiles(current)
        return current[:6]


def profile_state_path(name: str) -> Path:
    """Fichier d'état (profil actif/inactif) d'un profil."""
    return profile_dir(name) / PROFILE_STATE_FILE


def is_profile_enabled(name: str) -> bool:
    """True si le profil participe aux collectes et à la planification."""
    slug = slugify(name)
    if not slug:
        return False
    path = profile_state_path(slug)
    if not path.exists():
        return True
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    return bool(data.get("enabled", True)) if isinstance(data, dict) else True


def enabled_profiles() -> list[str]:
    """Profils actifs, dans l'ordre alphabétique."""
    return [name for name in list_profiles() if is_profile_enabled(name)]


def set_profile_enabled(name: str, enabled: bool) -> None:
    """Active ou désactive un profil sans modifier ses réglages de recherche."""
    slug = slugify(name)
    if slug not in list_profiles():
        raise ValueError("Profil introuvable.")
    path = profile_state_path(slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps({"enabled": bool(enabled)}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def load_active_profile() -> str | None:
    """Profil actif mémorisé entre deux lancements (None si absent/invalide)."""
    try:
        name = config.ACTIVE_PROFILE_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return name if name in list_profiles() else None


def save_active_profile(name: str) -> None:
    """Mémorise le profil actif pour le prochain démarrage de l'interface."""
    try:
        config.ACTIVE_PROFILE_FILE.parent.mkdir(parents=True, exist_ok=True)
        config.ACTIVE_PROFILE_FILE.write_text(
            str(name).strip() + "\n", encoding="utf-8"
        )
    except OSError:
        pass


def data_dir() -> Path:
    """Dossier data/ qui contient les profils personnels (jamais versionnés)."""
    return config.DATA_DIR


def templates_dir() -> Path:
    """Dossier des modèles de profils livrés avec le programme."""
    return config.BASE_DIR / "profile_templates"


def profiles_initialized() -> bool:
    """True si l'initialisation des profils a déjà eu lieu sur cette installation."""
    return (data_dir() / PROFILES_MARKER).is_file()


def _mark_profiles_initialized() -> None:
    """Pose le marqueur d'initialisation (une seule fois)."""
    marker = data_dir() / PROFILES_MARKER
    if marker.exists():
        return
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(
            f"{datetime.now():%Y-%m-%d %H:%M:%S}\n", encoding="utf-8"
        )
    except OSError as exc:
        logger.warning("Marqueur d'initialisation des profils non écrit : %s", exc)


def seed_example_profile() -> str | None:
    """Copie le modèle d'exemple dans data/profiles/exemple.

    Renvoie le slug créé (ou déjà présent), ou None si le modèle est absent
    ou si la copie a échoué. N'écrase jamais un profil existant.
    """
    template = templates_dir() / EXAMPLE_PROFILE
    target = config.PROFILES_DIR / EXAMPLE_PROFILE
    if target.is_dir():
        return EXAMPLE_PROFILE
    if not template.is_dir():
        logger.warning("Modèle de profil d'exemple introuvable : %s", template)
        return None

    try:
        shutil.copytree(template, target)
    except OSError as exc:
        logger.warning("Profil d'exemple non créé : %s", exc)
        shutil.rmtree(target, ignore_errors=True)
        return None

    try:
        ensure_collect_bat(EXAMPLE_PROFILE)
    except OSError as exc:
        logger.warning(
            "Script de collecte non créé pour %s : %s", EXAMPLE_PROFILE, exc
        )
    return EXAMPLE_PROFILE


def ensure_profiles() -> None:
    """Prépare data/profiles et le profil d'exemple.

    - profils existants : répare les scripts de collecte manquants ;
    - installation neuve : copie de profile_templates/exemple ;
    - profils supprimés volontairement : le marqueur empêche leur recréation.
    """
    config.PROFILES_DIR.mkdir(parents=True, exist_ok=True)

    if list_profiles():
        ensure_collect_bats()
        _mark_profiles_initialized()
        return

    if profiles_initialized():
        return

    if seed_example_profile():
        logger.info("Profil d'exemple créé : %s", EXAMPLE_PROFILE)
    else:
        # Modèle absent : créer un profil vide pour que l'application démarre.
        try:
            ensure_profile(config.DEFAULT_PROFILE)
        except OSError as exc:
            logger.warning(
                "Profil par défaut non créé pour %s : %s",
                config.DEFAULT_PROFILE,
                exc,
            )
    _mark_profiles_initialized()


def ensure_profile(name: str) -> str:
    """Crée le dossier du profil s'il n'existe pas. Renvoie le slug."""
    slug = slugify(name)
    if not slug:
        raise ValueError("Nom de profil invalide.")
    (config.PROFILES_DIR / slug).mkdir(parents=True, exist_ok=True)
    ensure_collect_bat(slug)
    return slug


def blank_settings() -> dict:
    """Réglages d'un profil neuf : aucun terme, mot-clé ni scoring repris."""
    return {
        "search": {"search_terms": []},
        "filters": {
            "title_keywords": [],
            "description_keywords": [],
            "reject_keywords": [],
            "description_reject_keywords": [],
        },
        "scoring": {},
        "discord": {},
    }


def create_profile(name: str, copy_from: str | None = None) -> str:
    """Crée un profil. copy_from copie uniquement settings.json (pas l'historique)."""
    slug = slugify(name)
    if not slug:
        raise ValueError("Nom de profil invalide.")

    target = config.PROFILES_DIR / slug
    if target.exists():
        raise ValueError(f"Le profil « {slug} » existe déjà.")

    if copy_from:
        source = config.PROFILES_DIR / slugify(copy_from)
        if not source.is_dir():
            raise ValueError("Profil source introuvable.")
        shutil.copytree(
            source,
            target,
            ignore=shutil.ignore_patterns(
                "jobs_*.csv", "jobs_seen.json", "discord_webhook.txt"
            ),
        )
    else:
        target.mkdir(parents=True, exist_ok=True)
        (target / "settings.json").write_text(
            json.dumps(blank_settings(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    # Script de collecte planifiable : créé avec le profil pour que
    # « Appliquer la fréquence » fonctionne immédiatement.
    ensure_collect_bat(slug)
    return slug


def collect_bat(slug: str) -> Path:
    """Script de collecte d'un profil (Collecte_<profil>.bat)."""
    return config.BASE_DIR / f"Collecte_{slug}.bat"


def _collect_bat_content(slug: str) -> str:
    """Contenu du script de collecte (venv prioritaire, sinon Python du PATH)."""
    return (
        "@echo off\n"
        "setlocal\n"
        'cd /d "%~dp0"\n'
        f"title GalliJobs Search - collecte {slug}\n"
        'if not exist "logs" mkdir "logs"\n'
        'set "PYTHONUTF8=1"\n'
        'set "PYTHONIOENCODING=utf-8"\n'
        'set "PYTHON=%~dp0.venv\\Scripts\\python.exe"\n'
        'if not exist "%PYTHON%" set "PYTHON=python"\n'
        f'"%PYTHON%" main.py --profile {slug} %* >> "logs\\collecte_{slug}.log" 2>&1\n'
    )


def ensure_collect_bat(slug: str) -> Path:
    """Crée ou met à niveau Collecte_<slug>.bat. Renvoie le chemin du script."""
    slug = slugify(slug)
    if not slug:
        raise ValueError("Nom de profil invalide.")
    path = collect_bat(slug)
    content = _collect_bat_content(slug).replace("\n", "\r\n")
    current = ""
    if path.is_file():
        try:
            current = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            current = ""
    # Un script généré sans PYTHONIOENCODING est réécrit ; un contenu
    # personnalisé est conservé.
    generated = (
        "main.py --profile" in current
        and f"collecte_{slug}.log" in current
    )
    if not path.is_file() or (
        generated and "PYTHONIOENCODING=utf-8" not in current
    ):
        path.write_bytes(content.encode("utf-8"))
    return path


def ensure_collect_bats() -> list[str]:
    """Crée les scripts manquants et met à niveau les scripts générés.

    Renvoie la liste des slugs pour lesquels un fichier a été créé.
    """
    created: list[str] = []
    for slug in list_profiles():
        existed = collect_bat(slug).is_file()
        try:
            ensure_collect_bat(slug)
        except OSError as exc:
            logger.warning("Script de collecte non créé pour %s : %s", slug, exc)
            continue
        if not existed:
            created.append(slug)
    return created


def _rename_collect_bat(old_slug: str, new_slug: str) -> str | None:
    """Renomme Collecte_<ancien_slug>.bat et met à jour le profil qu'il lance.

    Renvoie le nouveau nom de fichier, ou None si le profil n'a pas de
    script de collecte (ou si la cible existe déjà).
    """
    source = collect_bat(old_slug)
    if not source.is_file():
        return None
    target = collect_bat(new_slug)
    if target.exists():
        return None

    content = source.read_bytes()
    for old_value, new_value in (
        (f"--profile {old_slug}", f"--profile {new_slug}"),
        (f"collecte_{old_slug}.log", f"collecte_{new_slug}.log"),
        (f"collecte {old_slug}", f"collecte {new_slug}"),
    ):
        content = content.replace(old_value.encode(), new_value.encode())
    target.write_bytes(content)
    source.unlink()
    return target.name


def _rename_collect_log(old_slug: str, new_slug: str) -> bool:
    """Renomme logs/collecte_<ancien_slug>.log pour garder la continuité du journal."""
    source = config.LOG_DIR / f"collecte_{old_slug}.log"
    if not source.is_file():
        return False
    target = config.LOG_DIR / f"collecte_{new_slug}.log"
    if target.exists():
        return False
    source.rename(target)
    return True


def rename_profile(name: str, new_name: str) -> dict:
    """Renomme un profil : dossier, script de collecte et journal de log.

    L'historique (jobs_seen.json), le webhook Discord et les CSV suivent le
    dossier. Renvoie {"old", "new", "bat", "log"} où "bat" est le nouveau nom
    du script de collecte (None s'il n'y en a pas) et "log" indique si le
    journal a été renommé.
    """
    old_slug = slugify(name)
    new_slug = slugify(new_name)
    if not new_slug:
        raise ValueError("Nom de profil invalide.")
    profiles = list_profiles()
    if old_slug not in profiles:
        raise ValueError("Profil introuvable.")
    if new_slug == old_slug:
        raise ValueError("Le nouveau nom est identique au nom actuel.")
    if new_slug in profiles:
        raise ValueError(f"Le profil « {new_slug} » existe déjà.")

    (config.PROFILES_DIR / old_slug).rename(config.PROFILES_DIR / new_slug)

    with _FAVORITES_LOCK:
        favorites = _read_favorite_profiles()
        if favorites is not None and old_slug in favorites:
            try:
                _write_favorite_profiles(
                    [new_slug if item == old_slug else item for item in favorites]
                )
            except OSError as exc:
                logger.warning("Favoris non mis à jour après renommage : %s", exc)

    return {
        "old": old_slug,
        "new": new_slug,
        "bat": _rename_collect_bat(old_slug, new_slug),
        "log": _rename_collect_log(old_slug, new_slug),
    }


def delete_profile(name: str) -> None:
    """Déplace le profil dans data/profiles/.trash (récupérable à la main)."""
    slug = slugify(name)
    profiles = list_profiles()
    if slug not in profiles:
        raise ValueError("Profil introuvable.")
    if len(profiles) <= 1:
        raise ValueError("Impossible de supprimer le dernier profil.")

    trash = config.PROFILES_DIR / ".trash"
    trash.mkdir(parents=True, exist_ok=True)
    target = trash / f"{slug}-{datetime.now():%Y%m%d-%H%M%S}"
    (config.PROFILES_DIR / slug).rename(target)

    with _FAVORITES_LOCK:
        favorites = _read_favorite_profiles()
        if favorites is not None and slug in favorites:
            try:
                _write_favorite_profiles([item for item in favorites if item != slug])
            except OSError as exc:
                logger.warning("Favoris non mis à jour après suppression : %s", exc)

    # Le script de collecte du profil supprimé ne doit pas rester : sinon il
    # pourrait être replanifié ou recréer une tâche fantôme.
    try:
        collect_bat(slug).unlink()
    except OSError:
        pass

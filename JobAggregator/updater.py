"""updater.py — détection et installation des mises à jour depuis GitHub.

Le programme compare la version locale (fichier ``VERSION`` à la racine de
l'installation) à celle du dépôt officiel. Selon le mode choisi :

    - ``auto`` : la mise à jour s'installe seule dès que l'interface est
      inactive et qu'aucune collecte ne tourne ;
    - ``ask``  : l'interface propose la mise à jour, l'utilisateur décide ;
    - ``off``  : aucune vérification automatique n'est appliquée.

L'installation est confiée à un script PowerShell autonome écrit dans
``%LOCALAPPDATA%\\GalliJobs Search\\update\\`` : il télécharge l'installateur du
dépôt, arrête l'interface, lance l'action ``Update`` de l'installateur puis
relance l'icône. Les données (``data/``), les journaux et l'environnement
``.venv`` sont conservés, comme pour une mise à jour manuelle.
"""

from __future__ import annotations

import json
import base64
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

import requests

import config
import run_state

logger = logging.getLogger("updater")

REPO_URL = "https://github.com/adrienga-prog/GalliJobs_Search"
RAW_BASE = "https://raw.githubusercontent.com/adrienga-prog/GalliJobs_Search/main"
VERSION_URL = f"{RAW_BASE}/VERSION"
# L'API des contenus n'est pas servie par le CDN des fichiers bruts : une
# version publiée à l'instant y est visible tout de suite.
CONTENTS_URL = (
    "https://api.github.com/repos/adrienga-prog/GalliJobs_Search/contents/VERSION?ref=main"
)
INSTALLER_URL = f"{RAW_BASE}/installer/GalliJobs_Search_INSTALL.ps1"
ARCHIVE_URL = f"{REPO_URL}/archive/refs/heads/main.zip"
USER_AGENT = "GalliJobsSearch-Updater"

# Dossier du programme (JobAggregator/) et racine de l'installation.
BASE_DIR = config.BASE_DIR
INSTALL_DIR = BASE_DIR.parent
LOCAL_VERSION_FILE = INSTALL_DIR / "VERSION"

# Le mode et le résultat des vérifications vivent hors des profils : ils
# concernent le programme, pas une recherche.
STATE_DIR = (
    Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "GalliJobs Search" / "update"
)
STATE_FILE = STATE_DIR / "update_state.json"
APPLY_FILE = STATE_DIR / "update_apply.json"
LAUNCHER_FILE = STATE_DIR / "GalliJobsUpdate.ps1"
# Journal de l'installation : à côté des autres journaux du programme, pour
# qu'il se trouve avec interface.log et debug.log.
LOG_FILE = config.LOG_DIR / "update.log"

MODES = ("auto", "ask", "off")
# Par défaut, une nouvelle version est proposée : l'utilisateur clique sur
# « Installer maintenant ». Le mode `auto` reste disponible dans le bandeau.
DEFAULT_MODE = "ask"
# Vérification légère (un petit fichier texte) : toutes les heures, et à chaque
# démarrage sans attendre le cache.
CHECK_INTERVAL_SECONDS = 3600
# Une tentative automatique en échec n'est pas répétée avant ce délai.
AUTO_RETRY_SECONDS = 30 * 60
# En mode automatique, l'interface doit être inactive depuis ce délai : un
# réglage en cours de saisie ne doit pas être perdu par le redémarrage.
AUTO_IDLE_SECONDS = 180.0
HTTP_TIMEOUT = 8
# Au-delà, le marqueur d'installation en cours est considéré comme périmé.
APPLY_MAX_AGE_SECONDS = 30 * 60
# Cache de la détection des modifications Git locales (git status est coûteux).
LOCAL_CHANGES_TTL = 120.0

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_LOCAL_CHANGES_CACHE: dict[str, float | bool] = {"at": 0.0, "value": False}
_STATE_LOCK = threading.Lock()
_APPLY_LOCK = threading.Lock()


class UpdaterError(RuntimeError):
    """Erreur de vérification ou d'installation d'une mise à jour."""



# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------


def parse_version(text: object) -> tuple[int, ...]:
    """Renvoie les nombres d'une version (``1.3.0`` -> ``(1, 3, 0)``).

    Le préfixe ``v`` et un suffixe (``-beta``) sont ignorés. Une chaîne sans
    nombre renvoie un tuple vide, donc jamais comparable comme valide.
    """
    if not isinstance(text, str):
        return ()
    numbers = re.findall(r"\d+", text.strip().split("-")[0])
    return tuple(int(value) for value in numbers)


def is_newer(remote: object, current: object) -> bool:
    """True si ``remote`` est une version strictement plus récente."""
    remote_version = parse_version(remote)
    current_version = parse_version(current)
    if not remote_version:
        return False
    length = max(len(remote_version), len(current_version))
    padded_remote = remote_version + (0,) * (length - len(remote_version))
    padded_current = current_version + (0,) * (length - len(current_version))
    return padded_remote > padded_current


def current_version(path: Path | None = None) -> str:
    """Version installée, lue dans le fichier ``VERSION`` (``0.0.0`` sinon)."""
    target = path or LOCAL_VERSION_FILE
    try:
        for line in target.read_text(encoding="utf-8").splitlines():
            value = line.strip()
            if value:
                return value.lstrip("vV")
    except OSError:
        pass
    return "0.0.0"


def _decode_contents(payload: object) -> str:
    """Version contenue dans une réponse de l'API « contents » (base64)."""
    if not isinstance(payload, dict):
        return ""
    content = payload.get("content")
    if not isinstance(content, str) or payload.get("encoding") != "base64":
        return ""
    try:
        raw = base64.b64decode(content, validate=False)
        return raw.decode("utf-8").strip().lstrip("vV")
    except (ValueError, UnicodeDecodeError, TypeError):
        return ""


def fetch_remote_version() -> str:
    """Version publiée sur le dépôt officiel.

    L'API GitHub est interrogée en premier : le CDN des fichiers bruts garde
    ``VERSION`` quelques minutes, une version publiée à l'instant ne s'y voit
    pas encore. En cas d'échec (quota anonyme, réseau), le fichier brut sert de
    repli. Lève :class:`UpdaterError` si les deux échouent.
    """
    headers = {"User-Agent": USER_AGENT, "Cache-Control": "no-cache"}
    try:
        response = requests.get(CONTENTS_URL, timeout=HTTP_TIMEOUT, headers=headers)
        response.raise_for_status()
        value = _decode_contents(response.json())
        if parse_version(value):
            return value
    except (requests.RequestException, ValueError) as exc:
        logger.debug("API GitHub indisponible (%s) : lecture du fichier brut.", exc)

    try:
        response = requests.get(
            f"{VERSION_URL}?v={time.time_ns()}", timeout=HTTP_TIMEOUT, headers=headers
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise UpdaterError(f"Dépôt injoignable : {exc}") from exc
    lines = response.text.strip().splitlines()
    value = (lines[0].strip() if lines else "").lstrip("vV")
    if not parse_version(value):
        raise UpdaterError("Version publiée illisible.")
    return value


def _display(timestamp: float | None) -> str | None:
    if not timestamp:
        return None
    try:
        return datetime.fromtimestamp(float(timestamp)).strftime("%d/%m/%Y %H:%M:%S")
    except (OSError, OverflowError, TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# État persistant (mode, dernière vérification, dernière tentative)
# ---------------------------------------------------------------------------


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict) -> None:
    # Le serveur HTTP et la surveillance écrivent l'état depuis deux threads :
    # un verrou évite deux remplacements simultanés du même fichier.
    with _STATE_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        temporary.replace(path)


def _read_state() -> dict:
    state = _read_json(STATE_FILE)
    if not state.get("mode_migrated"):
        # Les premières versions installaient l'installation automatique par
        # défaut : la mise à jour redevient une proposition, une seule fois.
        if state.get("mode") == "auto":
            state["mode"] = "ask"
        state["mode_migrated"] = True
        _write_state(state)
    if state.get("mode") not in MODES:
        state["mode"] = DEFAULT_MODE
    return state


def _write_state(state: dict) -> None:
    _write_json(STATE_FILE, state)


def mode() -> str:
    """Mode courant : ``auto``, ``ask`` ou ``off``."""
    return str(_read_state().get("mode") or DEFAULT_MODE)


def set_mode(value: str) -> dict:
    """Change le mode de mise à jour et renvoie l'état complet."""
    candidate = str(value or "").strip().lower()
    if candidate not in MODES:
        raise ValueError("Mode de mise à jour inconnu.")
    state = _read_state()
    state["mode"] = candidate
    if candidate == "auto":
        # Réactiver l'automatique annule un report et une tentative en échec.
        state["snooze_until"] = 0
        state["last_attempt_version"] = None
    _write_state(state)
    logger.info("Mises à jour : mode %s", candidate)
    return status()


def snooze(hours: float = 6.0) -> dict:
    """Reporte la proposition de mise à jour du nombre d'heures demandé."""
    state = _read_state()
    state["snooze_until"] = time.time() + max(0.5, float(hours)) * 3600
    _write_state(state)
    logger.info("Mises à jour : reportées de %s h", hours)
    return status()


# ---------------------------------------------------------------------------
# Vérification et état public
# ---------------------------------------------------------------------------


def check(force: bool = False) -> dict:
    """Interroge le dépôt au plus une fois par intervalle, sans lever d'erreur.

    Un échec réseau est mémorisé (``last_error``) et renvoyé dans l'état : la
    vérification suivante réessaiera. Sans ``force``, une vérification récente
    est réutilisée.
    """
    state = _read_state()
    now = time.time()
    checked = float(state.get("checked_at") or 0)
    if not force and checked and now - checked < CHECK_INTERVAL_SECONDS:
        return status()
    logger.info("Mise à jour : vérification du dépôt%s…", " (forcée)" if force else "")
    try:
        remote = fetch_remote_version()
    except UpdaterError as exc:
        state.update(
            checked_at=now,
            checked_display=_display(now),
            last_error=str(exc),
        )
        _write_state(state)
        logger.warning("Vérification de mise à jour impossible : %s", exc)
        return status()
    state.update(
        checked_at=now,
        checked_display=_display(now),
        remote_version=remote,
        last_error=None,
    )
    _write_state(state)
    installed = current_version()
    if is_newer(remote, installed):
        logger.info("Mise à jour disponible : %s (installée : %s).", remote, installed)
    else:
        logger.info("Mise à jour : installation à jour (%s).", installed)
    return status()


def _snoozed(state: dict) -> bool:
    return time.time() < float(state.get("snooze_until") or 0)


def _page_busy(state: dict) -> bool:
    """True tant que la page ouverte signale des réglages non enregistrés."""
    return time.time() < float(state.get("page_busy_until") or 0)


def set_page_busy(busy: bool, minutes: float = 15.0) -> dict:
    """Signale des réglages non enregistrés dans la page ouverte.

    La page renouvelle son signal tant qu'elle reste modifiée ; le délai évite
    qu'un onglet fermé sans enregistrer bloque les mises à jour indéfiniment.
    """
    state = _read_state()
    state["page_busy_until"] = (
        time.time() + max(1.0, float(minutes)) * 60 if busy else 0
    )
    _write_state(state)
    return status()


def _local_changes() -> bool:
    """True si le dossier d'installation Git porte des modifications locales.

    Une mise à jour automatique écraserait ce travail : elle est alors
    seulement proposée. Le résultat est mis en cache quelques minutes, car
    ``git status`` est appelé à chaque état affiché.
    """
    now = time.time()
    cached_at = float(_LOCAL_CHANGES_CACHE["at"])
    if now - cached_at < LOCAL_CHANGES_TTL:
        return bool(_LOCAL_CHANGES_CACHE["value"])
    value = False
    if (INSTALL_DIR / ".git").exists():
        git = _which("git")
        if git:
            try:
                completed = subprocess.run(
                    [git, "-C", str(INSTALL_DIR), "status", "--porcelain"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    creationflags=_CREATE_NO_WINDOW,
                )
                value = bool(completed.stdout.strip())
            except (OSError, subprocess.SubprocessError):
                value = False
    _LOCAL_CHANGES_CACHE.update(at=now, value=value)
    return value


def _which(name: str) -> str | None:
    """Chemin d'un exécutable du PATH (``None`` s'il est absent)."""
    return shutil.which(name)


def _installer_path() -> Path | None:
    """Installateur présent dans l'installation (racine ou ``installer/``)."""
    for candidate in (
        INSTALL_DIR / "GalliJobs_Search_INSTALL.ps1",
        INSTALL_DIR / "installer" / "GalliJobs_Search_INSTALL.ps1",
    ):
        if candidate.is_file():
            return candidate
    return None


def apply_in_progress() -> bool:
    """True tant que le script d'installation lancé n'a pas terminé."""
    data = _read_json(APPLY_FILE)
    if not data:
        return False
    started = float(data.get("started_at") or 0)
    if time.time() - started > APPLY_MAX_AGE_SECONDS:
        _forget_apply()
        return False
    if data.get("pid") and run_state.pid_alive(data.get("pid")):
        return True
    _forget_apply()
    return False


def _forget_apply() -> None:
    try:
        APPLY_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def _windows() -> bool:
    """True sous Windows : la mise à jour s'appuie sur PowerShell."""
    return os.name == "nt"


def blocked_reason(automatic: bool = True) -> str | None:
    """Raison qui empêche une mise à jour, ou ``None`` si elle est possible.

    ``automatic`` ajoute les garde-fous propres au mode automatique : les
    modifications Git locales restent possibles pour une demande explicite.
    """
    if not _windows():
        return "La mise à jour automatique est disponible sous Windows uniquement."
    if _installer_path() is None:
        return "Installateur introuvable dans le dossier d'installation."
    if apply_in_progress():
        return "Une mise à jour est déjà en cours."
    holder = run_state.lock_holder()
    if holder:
        return (
            "Une collecte est en cours (profil "
            f"« {holder.get('profile')} ») : la mise à jour attend sa fin."
        )
    if automatic and _page_busy(_read_state()):
        return "Des réglages non enregistrés sont ouverts dans la page."
    if automatic and _local_changes():
        return (
            "Des modifications locales sont présentes dans le dossier "
            "d'installation : mise à jour automatique suspendue."
        )
    return None


def status() -> dict:
    """État complet des mises à jour, tel que l'interface l'affiche."""
    state = _read_state()
    installed = current_version()
    remote = str(state.get("remote_version") or "")
    applying = apply_in_progress()
    blocked = blocked_reason(automatic=not applying)
    return {
        "current": installed,
        "remote": remote,
        "available": bool(remote) and is_newer(remote, installed),
        "mode": str(state.get("mode") or DEFAULT_MODE),
        "applying": applying,
        "blocked": blocked,
        "snoozed": _snoozed(state),
        "checked_at": state.get("checked_display"),
        "last_error": state.get("last_error"),
        "install_dir": str(INSTALL_DIR),
        "repo_url": REPO_URL,
        "log_path": str(LOG_FILE),
    }


# ---------------------------------------------------------------------------
# Script d'installation autonome
# ---------------------------------------------------------------------------

# ASCII uniquement : Windows PowerShell 5.1 lit ce fichier sans problème, même
# sans BOM. Les jetons @@...@@ sont remplacés par build_launcher_script().
_LAUNCHER_TEMPLATE = r"""# GalliJobs Search - installation d'une mise a jour.
# Genere par JobAggregator/updater.py.
# Usage : powershell -NoProfile -ExecutionPolicy Bypass -File GalliJobsUpdate.ps1 `
#             -InstallDir "C:\GalliJobs_Search" -Version 1.3.8
param(
    [Parameter(Mandatory = $true)][string]$InstallDir,
    [string]$Version = "@@VERSION@@",
    [string]$Marker = "",
    [string]$LogPath = "",
    [string]$RepoUrl = "@@REPO_URL@@",
    [string]$InstallerUrl = "@@INSTALLER_URL@@"
)

$ErrorActionPreference = "Continue"
# Le journal vit avec ceux du programme (logs/update.log) ; un emplacement de
# secours evite de perdre la trace si le dossier n'est pas encore la.
if ($LogPath) {
    $log = $LogPath
    $logDir = Split-Path -Parent $LogPath
    if ($logDir -and -not (Test-Path -LiteralPath $logDir)) {
        New-Item -ItemType Directory -Path $logDir -Force | Out-Null
    }
} else {
    $log = Join-Path $PSScriptRoot "update.log"
}
$app = Join-Path $InstallDir "JobAggregator"

function Write-Log {
    param([string]$Text)
    try {
        $line = (Get-Date).ToString("s") + "  " + $Text
        Add-Content -LiteralPath $log -Value $line -Encoding UTF8
    } catch { }
}

function Show-ErrorBox {
    param([string]$Text)
    try {
        Add-Type -AssemblyName System.Windows.Forms
        [void][System.Windows.Forms.MessageBox]::Show(
            $Text, "GalliJobs Search",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Warning)
    } catch { }
}

function Clear-Marker {
    if ($Marker -and (Test-Path -LiteralPath $Marker)) {
        Remove-Item -LiteralPath $Marker -Force -ErrorAction SilentlyContinue
    }
}

# Filet de securite : une erreur inattendue laisse une trace et previent
# l'utilisateur au lieu de laisser l'interface arretee sans explication.
trap {
    Write-Log ("ERREUR INATTENDUE : " + $_.Exception.Message)
    Show-ErrorBox ("La mise a jour vers " + $Version + " a echoue." +
        [Environment]::NewLine + $_.Exception.Message +
        [Environment]::NewLine + [Environment]::NewLine + "Journal : " + $log)
    Clear-Marker
    exit 1
}

function Get-CollectionHolder {
    # Une collecte en cours bloque la mise a jour : elle serait tuee.
    $lock = Join-Path $app "data\collecte.lock"
    if (-not (Test-Path -LiteralPath $lock)) { return $null }
    try {
        $holder = Get-Content -LiteralPath $lock -Raw | ConvertFrom-Json
    } catch {
        return $null
    }
    if (-not $holder -or -not $holder.pid) { return $null }
    if (Get-Process -Id ([int]$holder.pid) -ErrorAction SilentlyContinue) {
        return $holder
    }
    return $null
}

Write-Log ("Mise a jour vers " + $Version + " demandee pour " + $InstallDir)
$holder = Get-CollectionHolder
if ($holder) {
    Write-Log ("Collecte en cours (PID " + $holder.pid + ") : mise a jour reportee.")
    Clear-Marker
    exit 4
}

# Laisse a la page le temps d'afficher l'information avant l'arret.
Start-Sleep -Seconds 2
Write-Log "Arret de l'interface."
$stopper = Join-Path $app "Arreter_serveur.ps1"
if (Test-Path -LiteralPath $stopper) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $stopper -Port 8000 | Out-Null
    Write-Log ("Arreter_serveur.ps1 termine (code " + $LASTEXITCODE + ").")
} else {
    Write-Log ("Arreter_serveur.ps1 absent : " + $stopper)
}
$boundary = $InstallDir.TrimEnd('\') + '\'
$killed = 0
try {
    Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction Stop |
        Where-Object {
            ($_.CommandLine -and $_.CommandLine.IndexOf($boundary, [StringComparison]::OrdinalIgnoreCase) -ge 0) -or
            ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($boundary, [StringComparison]::OrdinalIgnoreCase))
        } |
        ForEach-Object {
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
            $killed++
        }
} catch {
    Write-Log ("Arret automatique incomplet : " + $_.Exception.Message)
}
Write-Log ("Processus de l'installation arretes : " + $killed + ".")
# Un serveur peut survivre au filtre (chemin inattendu) : le port tranche.
$owner = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -First 1
if ($owner) {
    Write-Log ("Port 8000 encore tenu par le PID " + $owner.OwningProcess + " : arret force.")
    Stop-Process -Id ([int]$owner.OwningProcess) -Force -ErrorAction SilentlyContinue
}
$freed = $false
for ($attempt = 0; $attempt -lt 40; $attempt++) {
    if (-not (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)) {
        $freed = $true
        break
    }
    Start-Sleep -Milliseconds 250
}
if ($freed) {
    Write-Log "Port 8000 libre."
} else {
    Write-Log "Port 8000 toujours occupe : la mise a jour continue."
}

# L'installateur est telecharge a chaque fois : c'est celui du depot qui
# applique les regles de la version publiee.
$tempInstaller = $null
$installer = $null
Write-Log ("Telechargement de l'installateur : " + $InstallerUrl)
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $tempInstaller = Join-Path $env:TEMP ("GalliJobs_INSTALL_" + [guid]::NewGuid().ToString("N") + ".ps1")
    Invoke-WebRequest -Uri $InstallerUrl -OutFile $tempInstaller -UseBasicParsing -TimeoutSec 60
    if (Test-Path -LiteralPath $tempInstaller) {
        $installer = $tempInstaller
        Write-Log ("Installateur telecharge (" + (Get-Item -LiteralPath $tempInstaller).Length + " octets).")
    }
} catch {
    Write-Log ("Telechargement de l'installateur impossible : " + $_.Exception.Message)
}
if (-not $installer) {
    foreach ($candidate in @(
        (Join-Path $InstallDir "GalliJobs_Search_INSTALL.ps1"),
        (Join-Path $InstallDir "installer\GalliJobs_Search_INSTALL.ps1"))) {
        if (Test-Path -LiteralPath $candidate) {
            $installer = $candidate
            break
        }
    }
    if ($installer) { Write-Log "Installateur local utilise." }
}
if (-not $installer) {
    Write-Log "Aucun installateur disponible : mise a jour abandonnee."
    exit 1
}

Write-Log "Installation de la mise a jour."
& powershell -NoProfile -ExecutionPolicy Bypass -File $installer -Action Update `
    -InstallDir $InstallDir -RepoUrl $RepoUrl -Silent -NoPause -NoLaunch
$code = $LASTEXITCODE
Write-Log ("Installateur termine (code " + $code + ").")

# L'interface est relancee dans tous les cas : elle repart avec la nouvelle
# version, ou avec celle qui reste si l'installation a echoue.
$pythonw = Join-Path $app ".venv\Scripts\pythonw.exe"
$relaunched = $false
if (Test-Path -LiteralPath $pythonw) {
    try {
        $tray = Join-Path $app "tray_app.py"
        Start-Process -FilePath $pythonw -ArgumentList ('"' + $tray + '"') -WorkingDirectory $app | Out-Null
        $relaunched = $true
        Write-Log ("Icone relancee : " + $pythonw)
    } catch {
        Write-Log ("Relance de l'icone impossible : " + $_.Exception.Message)
    }
} else {
    Write-Log ("Environnement introuvable : " + $pythonw)
}
if (-not $relaunched) {
    $bat = Join-Path $app "Demarrer_interface.bat"
    if (Test-Path -LiteralPath $bat) {
        Start-Process -FilePath $bat -WorkingDirectory $app | Out-Null
        $relaunched = $true
        Write-Log ("Lanceur utilise : " + $bat)
    }
}
$listening = $false
if ($relaunched) {
    for ($attempt = 0; $attempt -lt 120; $attempt++) {
        if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
            $listening = $true
            break
        }
        Start-Sleep -Milliseconds 500
    }
}
if ($listening) {
    Write-Log "Interface a l'ecoute sur http://127.0.0.1:8000/."
} elseif ($relaunched) {
    Write-Log "Interface relancee, mais le port 8000 ne repond pas encore."
} else {
    Write-Log "Interface non relancee."
}

if ($code -ne 0) {
    Show-ErrorBox ("La mise a jour vers " + $Version + " a echoue." +
        [Environment]::NewLine + "L'interface repart avec la version installee." +
        [Environment]::NewLine + [Environment]::NewLine + "Journal : " + $log)
} elseif (-not $relaunched) {
    Show-ErrorBox ("La mise a jour vers " + $Version + " est installee," +
        " mais l'interface n'a pas pu etre relancee." +
        [Environment]::NewLine + [Environment]::NewLine + "Journal : " + $log)
}

Clear-Marker
if ($tempInstaller -and (Test-Path -LiteralPath $tempInstaller)) {
    Remove-Item -LiteralPath $tempInstaller -Force -ErrorAction SilentlyContinue
}
exit $code
"""


def build_launcher_script(
    install_dir: Path,
    repo_url: str = ARCHIVE_URL,
    installer_url: str = INSTALLER_URL,
    version: str = "0.0.0",
) -> str:
    """Texte du script PowerShell qui applique la mise à jour.

    Les adresses du dépôt sont figées dans le script : il ne télécharge que
    l'installateur officiel. Le résultat est en ASCII, avec des fins de ligne
    CRLF, pour Windows PowerShell 5.1.
    """
    script = _LAUNCHER_TEMPLATE
    for token, value in (
        ("@@REPO_URL@@", str(repo_url)),
        ("@@INSTALLER_URL@@", str(installer_url)),
        ("@@VERSION@@", str(version)),
    ):
        script = script.replace(token, value)
    if "@@" in script:
        raise UpdaterError("Script de mise à jour incomplet.")
    return script.replace("\r\n", "\n").replace("\n", "\r\n")


# ---------------------------------------------------------------------------
# Lancement de la mise à jour
# ---------------------------------------------------------------------------


def apply(source: str = "manual") -> dict:
    """Lance la mise à jour dans un script détaché (un seul lancement à la fois).

    La surveillance automatique et la page peuvent demander la mise à jour au
    même moment : le verrou garantit un seul script d'installation.
    """
    with _APPLY_LOCK:
        return _apply_locked(source)


def _apply_locked(source: str) -> dict:
    """Corps de :func:`apply`, exécuté sous verrou.

    La réponse est envoyée avant l'arrêt de l'interface : le script attend
    deux secondes, arrête le serveur, applique la mise à jour puis relance
    l'icône. Lève :class:`UpdaterError` si un garde-fou s'y oppose ou si le
    script ne peut pas être lancé.
    """
    if not _windows():
        raise UpdaterError(
            "La mise à jour automatique est disponible sous Windows uniquement."
        )
    if apply_in_progress():
        raise UpdaterError("Une mise à jour est déjà en cours.")
    holder = run_state.lock_holder()
    if holder:
        raise UpdaterError(
            "Une collecte est en cours (profil "
            f"« {holder.get('profile')} », PID {holder.get('pid')}) : "
            "relancez la mise à jour après sa fin."
        )
    if _installer_path() is None:
        raise UpdaterError("Installateur introuvable : réinstallez le programme.")

    state = _read_state()
    version = str(state.get("remote_version") or current_version())
    logger.info("Mise à jour %s : préparation (%s).", version, source)
    script = build_launcher_script(INSTALL_DIR, version=version)
    try:
        LAUNCHER_FILE.parent.mkdir(parents=True, exist_ok=True)
        # `newline=""` : le script contient déjà ses fins de ligne CRLF.
        LAUNCHER_FILE.write_text(script, encoding="utf-8", newline="")
        logger.debug("Mise à jour : script écrit dans %s", LAUNCHER_FILE)
    except OSError as exc:
        logger.error("Mise à jour : script non écrit (%s).", exc)
        raise UpdaterError(f"Script de mise à jour non écrit : {exc}") from exc

    command = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(LAUNCHER_FILE),
        "-InstallDir",
        str(INSTALL_DIR),
        "-Version",
        version,
        "-Marker",
        str(APPLY_FILE),
        "-LogPath",
        str(LOG_FILE),
    ]
    logger.debug("Mise à jour : commande %s", " ".join(command))
    try:
        process = subprocess.Popen(
            command,
            cwd=str(LAUNCHER_FILE.parent),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
    except OSError as exc:
        logger.error("Mise à jour : lancement impossible (%s).", exc)
        raise UpdaterError(f"Impossible de lancer l'installateur : {exc}") from exc

    _write_json(
        APPLY_FILE,
        {
            "started_at": time.time(),
            "pid": process.pid,
            "version": version,
            "source": source,
        },
    )
    state.update(
        last_attempt_version=version,
        last_attempt_at=time.time(),
        snooze_until=0,
    )
    _write_state(state)
    logger.info("Mise à jour %s lancée (%s, PID %s).", version, source, process.pid)
    return {
        **status(),
        "started": True,
        "message": f"Mise à jour {version} en cours d'installation.",
    }


def should_auto_apply(idle: float | None = None) -> str | None:
    """Version à installer automatiquement maintenant, sinon ``None``.

    ``idle`` est l'inactivité de l'interface en secondes ; en dessous de
    :data:`AUTO_IDLE_SECONDS`, la mise à jour attend pour ne pas interrompre
    une saisie.
    """
    state = _read_state()
    if str(state.get("mode") or DEFAULT_MODE) != "auto":
        return None
    installed = current_version()
    remote = str(state.get("remote_version") or "")
    if not remote or not is_newer(remote, installed):
        return None
    if _snoozed(state) or apply_in_progress() or blocked_reason():
        return None
    if state.get("last_attempt_version") == remote:
        last_attempt = float(state.get("last_attempt_at") or 0)
        if time.time() - last_attempt < AUTO_RETRY_SECONDS:
            return None
    if idle is not None and idle < AUTO_IDLE_SECONDS:
        return None
    return remote


def _auto_tick(idle_seconds: Callable[[], float] | None) -> None:
    """Une passe de la surveillance : vérification puis installation."""
    state = _read_state()
    checked = float(state.get("checked_at") or 0)
    if not checked or time.time() - checked >= CHECK_INTERVAL_SECONDS:
        check()
    version = should_auto_apply(idle_seconds() if idle_seconds else None)
    if not version:
        return
    try:
        apply(source="auto")
    except UpdaterError as exc:
        logger.info("Mise à jour automatique reportée : %s", exc)


def auto_update_loop(
    stop_event: threading.Event | None = None,
    interval: float = 60.0,
    active: Callable[[], bool] | None = None,
    idle_seconds: Callable[[], float] | None = None,
) -> None:
    """Surveille le dépôt en tâche de fond (bloquant, à lancer dans un thread).

    Un démarrage force une vérification, sans attendre le cache : c'est le
    moment où l'utilisateur s'attend à voir une nouvelle version. Ensuite
    chaque passe applique la mise à jour disponible. ``active`` indique si
    l'interface tourne : arrêtée depuis la page, elle ne doit pas être relancée
    par une mise à jour. ``stop_event`` arrête la boucle ; ``interval`` règle
    la période des passes.
    """
    stop = stop_event or threading.Event()
    try:
        if active is None or active():
            check(force=True)
    except Exception:  # noqa: BLE001 - la surveillance ne doit jamais mourir
        logger.exception("Vérification de démarrage ignorée.")
    while not stop.is_set():
        try:
            if active is None or active():
                _auto_tick(idle_seconds)
        except Exception:  # noqa: BLE001 - la surveillance ne doit jamais mourir
            logger.exception("Surveillance des mises à jour : passe ignorée.")
        if stop.wait(interval):
            return





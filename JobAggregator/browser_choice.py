"""Choix du navigateur piloté par Playwright (APEC, Jooble).

DataDome (APEC) et Cloudflare (Jooble) refusent les navigateurs headless : la
collecte ouvre donc un vrai navigateur, avec un profil persistant pour garder
le cookie d'une collecte à l'autre. Microsoft Edge n'est pas obligatoire : le
navigateur par défaut de Windows (celui qui ouvre l'interface) est utilisé en
priorité, puis Edge, Chrome, Opera, Chromium (build Playwright) et Firefox
(build Playwright) servent de repli.

- Edge et Chrome sont reconnus par leur canal Playwright (``channel``), qui
  retrouve l'installation Windows, y compris hors des dossiers habituels.
- Opera est un Chromium : il est lancé par son exécutable (pas de canal).
- Chromium et Firefox doivent être installés par Playwright
  (``playwright install chromium`` / ``playwright install firefox``). Le
  Firefox du système ne peut pas être piloté par Playwright.

Le module n'importe pas Playwright : l'instance est passée en paramètre, ce qui
permet de tester la sélection sans navigateur.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

# Ordre de préférence : navigateurs installés sur le système d'abord (ils se
# comportent comme un vrai navigateur d'utilisateur, ce que DataDome attend),
# builds Playwright ensuite.
DEFAULT_ORDER = ("msedge", "chrome", "opera", "chromium", "firefox")

# Chemins d'installation Windows, relatifs aux dossiers standards.
INSTALL_PATHS = {
    "msedge": ("Microsoft/Edge/Application/msedge.exe",),
    "chrome": ("Google/Chrome/Application/chrome.exe",),
    "opera": ("Opera/opera.exe", "Programs/Opera/opera.exe"),
    "chromium": ("Chromium/Application/chrome.exe",),
}

LABELS = {
    "msedge": "Microsoft Edge",
    "chrome": "Google Chrome",
    "opera": "Opera",
    "chromium": "Chromium (Playwright)",
    "firefox": "Firefox (Playwright)",
}

PROCESS_NAMES = {
    "msedge": "msedge.exe",
    "chrome": "chrome.exe",
    "opera": "opera.exe",
    # Le Chromium de Playwright et le Chromium système sont des « chrome.exe ».
    "chromium": "chrome.exe",
    "firefox": "firefox.exe",
}

# ProgId Windows (« Navigateur par défaut ») → navigateur. Firefox ajoute un
# suffixe au ProgId (« FirefoxURL-308046B0AF4A39CB ») : on compare le préfixe.
PROG_ID_KEYS = (
    ("MSEdgeHTM", "msedge"),
    ("MSEdgeDHTML", "msedge"),
    ("ChromeHTML", "chrome"),
    ("OperaStable", "opera"),
    ("OperaHTML", "opera"),
    ("FirefoxURL", "firefox"),
    ("FirefoxHTML", "firefox"),
)


@dataclass(frozen=True)
class BrowserChoice:
    """Navigateur retenu et façon de le lancer avec Playwright."""

    key: str
    label: str
    engine: str  # "chromium" ou "firefox"
    channel: str | None
    executable: Path | None
    process_name: str

    def launch_options(self) -> dict[str, object]:
        """Options à passer à ``launch_persistent_context``."""
        options: dict[str, object] = {}
        if self.channel:
            options["channel"] = self.channel
        if self.executable is not None:
            options["executable_path"] = str(self.executable)
        return options


def preference_order(preference: str | None = None) -> tuple[str, ...]:
    """Ordre d'essai : la préférence d'abord, puis le reste par défaut."""
    wanted = (preference or "auto").strip().lower()
    if wanted in DEFAULT_ORDER:
        return (wanted,) + tuple(key for key in DEFAULT_ORDER if key != wanted)
    return DEFAULT_ORDER


def key_from_prog_id(prog_id: str | None) -> str | None:
    """Navigateur correspondant à un ProgId Windows, ou None."""
    if not prog_id:
        return None
    text = str(prog_id).strip().lower()
    for prefix, key in PROG_ID_KEYS:
        if text.startswith(prefix.lower()):
            return key
    return None


def _default_prog_id() -> str | None:
    """ProgId du navigateur par défaut (association http), Windows seulement."""
    if not sys.platform.startswith("win"):
        return None
    try:
        import winreg
    except ImportError:  # pragma: no cover - Windows sans winreg
        return None
    key_path = (
        r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations"
        r"\http\UserChoice"
    )
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _kind = winreg.QueryValueEx(key, "ProgId")
    except OSError:
        return None
    return str(value) if value else None


def default_browser_key() -> str | None:
    """Navigateur par défaut du système (celui qui ouvre l'interface).

    C'est le navigateur que la personne utilise vraiment : il passe en tête
    de l'ordre d'essai. None si Windows ne l'indique pas (ou navigateur non
    géré, comme Brave ou Vivaldi).
    """
    return key_from_prog_id(_default_prog_id())


def default_browser_label() -> str | None:
    """Libellé du navigateur par défaut, ou None."""
    key = default_browser_key()
    return LABELS.get(key) if key else None


def _install_dirs() -> list[Path]:
    """Dossiers d'installation Windows usuels (variables d'environnement)."""
    dirs: list[Path] = []
    for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        value = os.environ.get(name)
        if value:
            dirs.append(Path(value))
    if not dirs:
        # Hors Windows : on retombe sur une racine standard, sans garantie.
        dirs.append(Path("/usr"))
    return dirs


def installed_executable(key: str) -> Path | None:
    """Exécutable d'un navigateur installé sur le poste, ou None."""
    relatives = INSTALL_PATHS.get(key)
    if not relatives:
        return None
    for base in _install_dirs():
        for relative in relatives:
            candidate = base / relative
            try:
                if candidate.is_file():
                    return candidate
            except OSError:  # chemin illisible : on essaie le suivant
                continue
    return None


def _playwright_build(playwright: object, key: str) -> Path | None:
    """Exécutable du build Playwright (chromium ou firefox), s'il est installé."""
    if playwright is None:
        return None
    browser_type = getattr(playwright, key, None)
    if browser_type is None:
        return None
    try:
        path = Path(str(browser_type.executable_path))
    except Exception:  # noqa: BLE001 - Playwright sans build installé
        return None
    try:
        return path if path.is_file() else None
    except OSError:
        return None


def detect(key: str, playwright: object = None) -> BrowserChoice | None:
    """Navigateur ``key`` s'il est utilisable sur ce poste, sinon None."""
    engine = "firefox" if key == "firefox" else "chromium"
    if key in {"chromium", "firefox"}:
        # Uniquement le build Playwright : le Firefox du système n'est pas
        # pilotable, et le Chromium système n'est pas cherché par Playwright.
        executable = _playwright_build(playwright, key)
        if executable is None:
            return None
        return BrowserChoice(
            key=key,
            label=LABELS[key],
            engine=engine,
            channel=None,
            executable=executable,
            process_name=PROCESS_NAMES[key],
        )

    executable = installed_executable(key)
    if executable is None:
        return None
    # Edge et Chrome : le canal Playwright retrouve l'installation (registre),
    # Opera n'en a pas et se lance par son exécutable.
    channel = key if key in {"msedge", "chrome"} else None
    return BrowserChoice(
        key=key,
        label=LABELS[key],
        engine=engine,
        channel=channel,
        executable=None if channel else executable,
        process_name=PROCESS_NAMES[key],
    )


def available(
    playwright: object = None, preference: str | None = None
) -> list[BrowserChoice]:
    """Navigateurs utilisables, dans l'ordre d'essai.

    Sans préférence explicite (« auto »), le navigateur **par défaut du
    système** — celui qui ouvre l'interface — passe devant ; les autres
    restent en repli s'il n'est pas installé ou pas pilotable.
    """
    wanted = (preference or "auto").strip().lower()
    if wanted not in DEFAULT_ORDER:
        wanted = default_browser_key() or "auto"
    choices: list[BrowserChoice] = []
    for key in preference_order(wanted):
        choice = detect(key, playwright)
        if choice is not None:
            choices.append(choice)
    return choices


def describe(choices: list[BrowserChoice]) -> str:
    """Liste lisible des navigateurs retenus (journaux, diagnostics)."""
    if not choices:
        return "aucun navigateur disponible"
    return ", ".join(choice.label for choice in choices)


def missing_hint() -> str:
    """Message d'aide quand aucun navigateur n'est disponible."""
    if sys.platform.startswith("win"):
        return (
            "Installez Microsoft Edge, Google Chrome ou Opera, ou exécutez "
            "« playwright install chromium » (ou « playwright install firefox »)."
        )
    return (
        "Installez « playwright install chromium » (ou « playwright install "
        "firefox ») : APEC et Jooble ont besoin d'un vrai navigateur."
    )



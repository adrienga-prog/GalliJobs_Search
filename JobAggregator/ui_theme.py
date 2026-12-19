"""ui_theme.py — personnalisation de l'interface (backoffice).

Le backoffice (/admin) affiche la page des réglages dans un cadre et permet
d'en modifier les textes et les couleurs sans toucher au code. Les valeurs
sont enregistrées dans un fichier commun à tous les profils, jamais versionné :

    data/ui_theme.json
    {
      "colors":       {"--bg": "#0b0c10"},   // thème sombre
      "colors_light": {"--bg": "#586881"},   // thème clair
      "texts":        {"#run-now": "Lancer une collecte"}
    }

- colors       : variables CSS du thème **sombre** (``:root`` de style.css) ;
- colors_light : variables CSS du thème **clair**
  (``:root[data-theme="light"]``), indépendantes des précédentes ;
- texts        : sélecteur CSS -> texte de remplacement (appliqué via
  textContent, donc jamais interprété comme du HTML).

Les valeurs par défaut ne sont jamais enregistrées : la feuille de style reste
la référence pour chaque thème, et « réinitialiser » suffit à revenir au thème
d'origine. Une couleur ou un sélecteur invalide est refusé (ValueError) pour
que le fichier enregistré reste toujours applicable par le navigateur.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import config

UI_THEME_FILE_NAME = "ui_theme.json"

# Thèmes éditables séparément (clé de stockage, sélecteur CSS dans style.css).
THEMES = ("dark", "light")

# Variables proposées dans le backoffice : (nom CSS, libellé, groupe).
COLOR_VARIABLES: tuple[tuple[str, str, str], ...] = (
    ("--bg", "Fond de page", "Surfaces"),
    ("--panel", "Cartes", "Surfaces"),
    ("--panel-2", "Cartes secondaires", "Surfaces"),
    ("--topbar-bg", "Barre du haut", "Surfaces"),
    ("--profilebar-bg", "Barre de profil", "Surfaces"),
    ("--info-bg", "Cartouches d'info (ⓘ)", "Surfaces"),
    ("--input-bg", "Champs de saisie", "Surfaces"),
    ("--pill-bg", "Pastilles du bandeau", "Surfaces"),
    ("--chip-bg", "Puces de mots-clés", "Surfaces"),
    ("--button-bg", "Boutons", "Surfaces"),
    ("--danger-button-bg", "Bouton rouge (Arrêter)", "Surfaces"),
    ("--activity-bg", "Bouton Activité", "Surfaces"),
    ("--restart-bg", "Bouton Relancer", "Surfaces"),
    ("--log-bg", "Journal", "Surfaces"),
    ("--toast-bg", "Notifications", "Surfaces"),
    ("--page-glow", "Halo de fond", "Surfaces"),
    ("--text", "Texte principal", "Textes"),
    ("--muted", "Texte secondaire", "Textes"),
    ("--accent", "Accent (liens, focus)", "Textes"),
    ("--accent-2", "Accent foncé", "Textes"),
    ("--text-on-primary", "Texte sur fond accentué", "Textes"),
    ("--pill-text", "Texte des pastilles", "Textes"),
    ("--chip-text", "Texte des puces", "Textes"),
    ("--activity-text", "Texte du bouton Activité", "Textes"),
    ("--card-icon", "Pictos des blocs", "Textes"),
    ("--credit-link-text", "Texte du lien « Voir le dépôt »", "Textes"),
    ("--danger-button-text", "Texte du bouton rouge", "Textes"),
    ("--border", "Bordures", "Bordures"),
    ("--pill-border", "Bordure des pastilles", "Bordures"),
    ("--danger-button-border", "Bordure du bouton rouge", "Bordures"),
    ("--pill-bg-hover", "Pastilles au survol", "États"),
    ("--activity-bg-hover", "Bouton Activité au survol", "États"),
    ("--restart-bg-hover", "Bouton Relancer au survol", "États"),
    ("--activity-bg-active", "Bouton Activité ouvert", "États"),
    ("--activity-bg-active-hover", "Bouton Activité ouvert, survol", "États"),
    ("--favorite-ring", "Filet du profil favori", "Bordures"),
    ("--danger-button-hover", "Bouton rouge au survol", "États"),
    ("--button-hover-border", "Bordure au survol", "Bordures"),
    ("--checkbox-border", "Bordure des cases", "Bordures"),
    ("--focus-ring", "Anneau de focus", "Bordures"),
    ("--danger", "Rouge (danger)", "États"),
    ("--ok", "Vert (succès)", "États"),
    ("--warning", "Orange (avertissement)", "États"),
    ("--warning-hover", "Orange au survol", "États"),
    ("--primary", "Boutons principaux", "États"),
)

COLOR_NAMES = tuple(name for name, _label, _group in COLOR_VARIABLES)
COLOR_NAMES_SET = frozenset(COLOR_NAMES)

# Couleurs acceptées : hexadécimal (3, 4, 6 ou 8 chiffres) ou fonction CSS.
COLOR_PATTERN = re.compile(
    r"^(?:#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})"
    r"|(?:rgb|rgba|hsl|hsla)\([0-9a-zA-Z.,%\s/-]*\))$"
)
# Une fonction couleur doit contenir au moins trois canaux : rgb(1,2) est
# syntaxiquement faux et serait ignoré par le navigateur.
COLOR_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")
MIN_COLOR_CHANNELS = 3
MAX_COLOR_LENGTH = 64

# Sélecteurs acceptés : pas d'accolade, de point-virgule ni de chevron, pour
# qu'un sélecteur ne puisse pas devenir du CSS ou du HTML.
SELECTOR_PATTERN = re.compile(r"^[A-Za-z0-9_.#\[\]=\"'~+*:()\s-]+$")
MAX_SELECTOR_LENGTH = 200
MAX_TEXT_LENGTH = 400

_ROOT_BLOCK = re.compile(r"^:root\s*\{(?P<body>.*?)^\}", re.S | re.M)
_LIGHT_BLOCK = re.compile(
    r'^:root\[data-theme="light"\]\s*\{(?P<body>.*?)^\}', re.S | re.M
)
_DECLARATION = re.compile(r"^\s*(--[a-z0-9-]+)\s*:\s*(.+?);\s*$", re.M)

FALLBACK_COLOR = "#000000"


class UIThemeError(ValueError):
    """Couleur ou sélecteur refusé : rien n'est enregistré."""


def theme_path() -> Path:
    """Fichier de personnalisation (commun à tous les profils)."""
    return config.DATA_DIR / UI_THEME_FILE_NAME


def _css_root_block() -> str:
    """Contenu du bloc « :root { … } » de web/style.css (chaîne vide si absent)."""
    path = config.BASE_DIR / "web" / "style.css"
    try:
        css = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    match = _ROOT_BLOCK.search(css)
    return match.group("body") if match else ""


def _css_light_block() -> str:
    """Contenu du bloc « :root[data-theme="light"] { … } » (vide si absent)."""
    path = config.BASE_DIR / "web" / "style.css"
    try:
        css = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    match = _LIGHT_BLOCK.search(css)
    return match.group("body") if match else ""


def _declarations(block: str) -> dict[str, str]:
    return {name: value.strip() for name, value in _DECLARATION.findall(block)}


def default_colors(theme: str = "dark") -> dict[str, str]:
    """Couleurs d'origine d'un thème, lues dans la feuille de style.

    Le thème clair hérite du bloc « :root » pour les variables qu'il ne
    redéfinit pas : sa valeur d'origine est donc celle du sombre.
    """
    dark = _declarations(_css_root_block())
    values = dict(dark)
    if theme == "light":
        values.update(_declarations(_css_light_block()))
    return {name: values.get(name, FALLBACK_COLOR) for name in COLOR_NAMES}


def css_color_names() -> frozenset[str]:
    """Variables de couleur déclarées dans style.css (thèmes sombre et clair).

    Elles sont acceptées même si le backoffice ne les liste pas encore : une
    variable ajoutée à la feuille de style est donc modifiable tout de suite,
    sans redémarrer le serveur.
    """
    values = dict(_declarations(_css_root_block()))
    for name, value in _declarations(_css_light_block()).items():
        values.setdefault(name, value)
    return frozenset(
        name
        for name, value in values.items()
        if name.startswith("--")
        and (valid_color(value) or value.strip().startswith("color-mix("))
    )


def known_color_names() -> frozenset[str]:
    """Variables acceptées par l'enregistrement (interface + feuille de style)."""
    return COLOR_NAMES_SET | css_color_names()


def variables_payload() -> list[dict[str, str]]:
    """Variables modifiables, avec leurs valeurs d'origine (pour le backoffice)."""
    dark = default_colors("dark")
    light = default_colors("light")
    return [
        {
            "name": name,
            "label": label,
            "group": group,
            "default": dark[name],
            "default_light": light[name],
        }
        for name, label, group in COLOR_VARIABLES
    ]


def _filter_colors(
    stored: object, allowed: frozenset[str] | None = None
) -> dict[str, str]:
    """Couleurs valides d'un jeu enregistré (nom connu et valeur acceptée)."""
    colors: dict[str, str] = {}
    if not isinstance(stored, dict):
        return colors
    names = allowed if allowed is not None else known_color_names()
    for name, value in stored.items():
        name = str(name).strip()
        value = str(value).strip()
        if name in names and valid_color(value):
            colors[name] = value
    return colors


def load() -> dict[str, Any]:
    """Personnalisation enregistrée : {colors, colors_light, texts}."""
    raw: Any = None
    path = theme_path()
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = None
    data = raw if isinstance(raw, dict) else {}

    allowed = known_color_names()
    colors = _filter_colors(data.get("colors"), allowed)
    colors_light = _filter_colors(data.get("colors_light"), allowed)

    texts: dict[str, str] = {}
    stored_texts = data.get("texts")
    if isinstance(stored_texts, dict):
        for selector, value in stored_texts.items():
            selector = str(selector).strip()
            value = str(value).strip()
            if valid_selector(selector) and value and len(value) <= MAX_TEXT_LENGTH:
                texts[selector] = value

    return {"colors": colors, "colors_light": colors_light, "texts": texts}


def _write_json(path: Path, data: dict[str, Any]) -> None:
    """Écrit un JSON de façon atomique (lève OSError en cas d'échec)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def valid_selector(selector: str) -> bool:
    """Vrai si le sélecteur peut être confié à querySelectorAll sans risque."""
    if not selector or len(selector) > MAX_SELECTOR_LENGTH:
        return False
    return bool(SELECTOR_PATTERN.match(selector))


def valid_color(value: object) -> bool:
    """Vrai si la valeur est une couleur CSS simple et complète."""
    text = str(value or "").strip()
    if not text or len(text) > MAX_COLOR_LENGTH or not COLOR_PATTERN.match(text):
        return False
    if text.startswith("#"):
        return True
    return len(COLOR_NUMBER.findall(text)) >= MIN_COLOR_CHANNELS


def clean_color(
    name: object, value: object, allowed: frozenset[str] | None = None
) -> tuple[str, str]:
    """Valide une couleur et renvoie (nom, valeur) normalisés."""
    key = str(name).strip()
    names = allowed if allowed is not None else known_color_names()
    if key not in names:
        raise UIThemeError(f"Couleur non modifiable : {key or '(vide)'}.")
    color = str(value).strip()
    if not valid_color(color):
        raise UIThemeError(
            f"Couleur invalide pour {key} : « {color} » "
            "(hexadécimal #rrggbb ou fonction rgb()/hsl())."
        )
    return key, color


def _clean_color_set(colors: object, theme: str) -> dict[str, str]:
    """Jeu de couleurs validé, sans les valeurs égales au thème d'origine."""
    if not isinstance(colors, dict):
        raise UIThemeError("« colors » doit être un objet JSON.")
    defaults = default_colors(theme)
    allowed = known_color_names()
    cleaned: dict[str, str] = {}
    for name, value in colors.items():
        key, color = clean_color(name, value, allowed)
        # Une valeur identique au thème d'origine n'est pas stockée : la
        # réinitialisation redevient un simple retrait de ligne.
        if color.lower() == defaults.get(key, "").lower():
            continue
        cleaned[key] = color
    return cleaned


def save(
    colors: object = None,
    colors_light: object = None,
    texts: object = None,
) -> dict[str, Any]:
    """Enregistre la personnalisation et renvoie l'état public.

    Un paramètre à None laisse la partie correspondante inchangée ; un
    dictionnaire vide l'efface. « colors » concerne le thème sombre,
    « colors_light » le thème clair : les deux jeux sont indépendants.
    Lève UIThemeError (ValueError) si une valeur est refusée : rien n'est
    alors écrit.
    """
    current = load()
    next_colors = dict(current["colors"])
    next_light = dict(current["colors_light"])
    next_texts = dict(current["texts"])

    if colors is not None:
        next_colors = _clean_color_set(colors, "dark")
    if colors_light is not None:
        next_light = _clean_color_set(colors_light, "light")

    if texts is not None:
        if not isinstance(texts, dict):
            raise UIThemeError("« texts » doit être un objet JSON.")
        next_texts = {}
        for selector, value in texts.items():
            key = str(selector).strip()
            text = str(value if value is not None else "").strip()
            if not text:
                # Texte vide : la personnalisation est supprimée.
                continue
            if not valid_selector(key):
                raise UIThemeError(
                    f"Sélecteur invalide : « {key} » "
                    "(ex. #run-now, .card h2, #settings label)."
                )
            if len(text) > MAX_TEXT_LENGTH:
                raise UIThemeError(
                    f"Texte trop long pour {key} : {len(text)} caractères "
                    f"(maximum {MAX_TEXT_LENGTH})."
                )
            next_texts[key] = text

    state = {"colors": next_colors, "colors_light": next_light, "texts": next_texts}
    if next_colors or next_light or next_texts:
        _write_json(theme_path(), state)
    else:
        reset()
    return public_state()


def reset() -> dict[str, Any]:
    """Supprime la personnalisation enregistrée (retour au thème d'origine)."""
    try:
        theme_path().unlink(missing_ok=True)
    except OSError:
        pass
    return public_state()


def public_state() -> dict[str, Any]:
    """État destiné au backoffice et à la page des réglages.

    « colors » (thème sombre) et « colors_light » (thème clair) ne contiennent
    que les personnalisations : la page peut donc les appliquer sans jamais
    geler les valeurs du thème.
    """
    saved = load()
    return {
        "colors": saved["colors"],
        "colors_light": saved["colors_light"],
        "texts": saved["texts"],
        "defaults": default_colors("dark"),
        "defaults_light": default_colors("light"),
        "variables": variables_payload(),
        "custom": bool(saved["colors"] or saved["colors_light"] or saved["texts"]),
        "file": str(theme_path()),
    }

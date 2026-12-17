"""ai_assist.py — assistant IA facultatif du générateur de mots-clés.

Le générateur local (scoring.generate_keywords_from_terms) ne sait réutiliser
que les mots des termes de recherche saisis : il ne peut pas deviner les
synonymes métier, les outils ni les intitulés voisins. Ce module ajoute, en
option, un appel à un modèle de langage pour compléter cette liste.

Compatible avec toute API « chat completions » au format OpenAI :
    - OpenAI      https://api.openai.com/v1          (clé requise)
    - Mistral AI  https://api.mistral.ai/v1          (clé requise)
    - Groq        https://api.groq.com/openai/v1     (clé requise)
    - OpenRouter  https://openrouter.ai/api/v1       (clé requise)
    - Ollama      http://127.0.0.1:11434/v1          (aucune clé, gratuit)
    - LM Studio   http://127.0.0.1:1234/v1           (aucune clé, gratuit)

Réglages globaux, communs à tous les profils et jamais versionnés :
    data/ai_assist.json  {"base_url": ..., "model": ..., "timeout_seconds": ...}
    data/ai_api_key.txt  clé en clair, lisible par l'utilisateur seul

La variable d'environnement GALLIJOBS_AI_API_KEY est prioritaire sur le
fichier (pratique pour un poste partagé ou une intégration continue).

Aucun appel réseau n'est tenté si l'assistant n'est pas prêt : l'interface
retombe alors sur le générateur local, sans erreur bloquante.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import requests

import config
from dedup import normalize_text

# Nom de la variable d'environnement qui remplace la clé du fichier.
ENV_API_KEY = "GALLIJOBS_AI_API_KEY"

# Bornes de sécurité sur ce qui part vers l'IA et ce qu'on accepte en retour.
MAX_TERMS = 60
MAX_KEYWORDS = 120
MAX_KEYWORD_LENGTH = 60

# Fournisseurs proposés dans l'interface (URL + modèle par défaut).
PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "openai",
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "needs_key": True,
    },
    {
        "id": "mistral",
        "label": "Mistral AI",
        "base_url": "https://api.mistral.ai/v1",
        "model": "mistral-small-latest",
        "needs_key": True,
    },
    {
        "id": "groq",
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
        "needs_key": True,
    },
    {
        "id": "openrouter",
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o-mini",
        "needs_key": True,
    },
    {
        "id": "ollama",
        "label": "Ollama (local, gratuit)",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "mistral",
        "needs_key": False,
    },
    {
        "id": "lmstudio",
        "label": "LM Studio (local, gratuit)",
        "base_url": "http://127.0.0.1:1234/v1",
        "model": "local-model",
        "needs_key": False,
    },
)

# Valeurs utilisées tant que l'utilisateur n'a rien enregistré.
DEFAULTS: dict[str, Any] = {
    "base_url": "https://api.openai.com/v1",
    "model": "gpt-4o-mini",
    "timeout_seconds": 45.0,
}

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


class AIAssistError(RuntimeError):
    """Assistant IA indisponible, mal configuré ou réponse inexploitable."""


def settings_path() -> Path:
    """Fichier de réglages de l'assistant (commun à tous les profils)."""
    return config.DATA_DIR / "ai_assist.json"


def key_path() -> Path:
    """Fichier qui contient la clé API (jamais renvoyée à l'interface)."""
    return config.DATA_DIR / "ai_api_key.txt"


def _as_float(value: object, default: float) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def is_local(base_url: str) -> bool:
    """Vrai pour un serveur local (Ollama, LM Studio) : aucune clé requise."""
    match = re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://([^/:]+)", base_url.strip())
    if not match:
        return False
    return match.group(1).lower() in LOCAL_HOSTS


def load_settings() -> dict[str, Any]:
    """Réglages enregistrés, complétés par les valeurs par défaut."""
    data: dict[str, Any] = {}
    path = settings_path()
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = None
        if isinstance(raw, dict):
            data = raw

    base_url = str(data.get("base_url") or "").strip() or DEFAULTS["base_url"]
    model = str(data.get("model") or "").strip() or DEFAULTS["model"]
    timeout = _as_float(data.get("timeout_seconds"), DEFAULTS["timeout_seconds"])
    return {
        "base_url": base_url.rstrip("/"),
        "model": model,
        "timeout_seconds": max(5.0, min(180.0, timeout)),
    }


def _write_json(path: Path, data: dict[str, Any]) -> None:
    """Écrit un JSON de façon atomique (lève OSError en cas d'échec)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def save_settings(
    base_url: object = None,
    model: object = None,
    timeout_seconds: object = None,
) -> dict[str, Any]:
    """Enregistre les réglages de l'assistant et renvoie l'état public.

    Lève ValueError si l'URL n'est pas une adresse http(s) valide.
    """
    current = load_settings()
    url = str(base_url if base_url is not None else current["base_url"]).strip()
    if not re.match(r"^https?://[^\s/]+", url):
        raise ValueError(
            "L'adresse de l'IA doit commencer par http:// ou https:// "
            "(ex. https://api.openai.com/v1)."
        )
    name = str(model if model is not None else current["model"]).strip()
    timeout = _as_float(
        timeout_seconds
        if timeout_seconds is not None
        else current["timeout_seconds"],
        current["timeout_seconds"],
    )
    _write_json(
        settings_path(),
        {
            "base_url": url.rstrip("/"),
            "model": name or DEFAULTS["model"],
            "timeout_seconds": max(5.0, min(180.0, timeout)),
        },
    )
    return public_state()


def api_key() -> str:
    """Clé API : variable d'environnement prioritaire, puis fichier local."""
    value = os.environ.get(ENV_API_KEY, "").strip()
    if value:
        return value
    try:
        return key_path().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def save_api_key(value: object) -> dict[str, Any]:
    """Enregistre la clé API (chaîne vide : la supprime)."""
    key = str(value or "").strip()
    if not key:
        clear_api_key()
        return public_state()
    path = key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(key + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return public_state()


def clear_api_key() -> None:
    """Supprime la clé enregistrée (l'éventuelle variable d'env reste active)."""
    try:
        key_path().unlink(missing_ok=True)
    except OSError:
        pass


def ready() -> bool:
    """Vrai si un appel a une chance d'aboutir (URL + clé ou serveur local)."""
    settings = load_settings()
    if not settings["base_url"]:
        return False
    return bool(api_key()) or is_local(settings["base_url"])


def public_state() -> dict[str, Any]:
    """État de l'assistant pour l'interface (sans jamais exposer la clé)."""
    settings = load_settings()
    return {
        **settings,
        "key_configured": bool(api_key()),
        "env_key": bool(os.environ.get(ENV_API_KEY, "").strip()),
        "local": is_local(settings["base_url"]),
        "ready": ready(),
        "presets": [dict(preset) for preset in PRESETS],
    }


# ---------------------------------------------------------------------------
# Appel du modèle
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """Tu aides à configurer un agrégateur d'offres d'emploi français.
À partir des termes de recherche fournis, tu proposes des mots-clés de filtrage.

Règles de réponse :
- réponds UNIQUEMENT par un objet JSON, sans texte autour ;
- format exact : {"keywords": ["..."], "reject_keywords": ["..."]} ;
- mots-clés en français, minuscules, sans accents, de 1 à 3 mots ;
- "keywords" : 40 à 80 mots-clés qui décrivent le métier, les intitulés
  proches, les outils et logiciels, les variantes masculin/féminin et
  singulier/pluriel réellement employés dans les offres d'emploi ;
- "reject_keywords" : 10 à 25 mots-clés qui signalent une offre hors sujet
  (autres métiers, encadrement commercial, fonctions support, etc.) ;
- aucun doublon, aucune ponctuation, aucun mot de deux lettres sans sens ;
- n'invente pas un métier qui n'a aucun rapport avec le contexte fourni."""


def _endpoint(base_url: str) -> str:
    """URL complète de l'API « chat completions »."""
    url = base_url.strip().rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    return f"{url}/chat/completions"


def _post_chat(
    messages: list[dict[str, str]],
    *,
    json_mode: bool = True,
    max_tokens: int = 1500,
) -> str:
    """Envoie une conversation au modèle et renvoie son texte de réponse."""
    settings = load_settings()
    headers = {"Content-Type": "application/json"}
    key = api_key()
    if key:
        headers["Authorization"] = f"Bearer {key}"

    payload: dict[str, Any] = {
        "model": settings["model"],
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    def _send(body: dict[str, Any]) -> requests.Response:
        return requests.post(
            _endpoint(settings["base_url"]),
            headers=headers,
            json=body,
            timeout=settings["timeout_seconds"],
        )

    try:
        response = _send(payload)
        # Certains serveurs locaux refusent « response_format » : on réessaie
        # sans (copie du corps : requests garde une référence au dictionnaire).
        if json_mode and response.status_code == 400:
            retry_body = dict(payload)
            retry_body.pop("response_format", None)
            response = _send(retry_body)
    except requests.RequestException as exc:
        raise AIAssistError(
            "Connexion à l'IA impossible ("
            f"{exc.__class__.__name__}). Vérifiez l'adresse, le réseau et, "
            "pour un serveur local, qu'il est bien démarré."
        ) from exc

    if response.status_code == 401:
        raise AIAssistError(
            "Clé API refusée (401) : vérifiez la clé enregistrée dans "
            "l'assistant IA."
        )
    if response.status_code == 404:
        raise AIAssistError(
            "Adresse ou modèle introuvable (404) : vérifiez l'URL de l'API "
            "(elle doit se terminer par /v1) et le nom du modèle."
        )
    if response.status_code == 429:
        raise AIAssistError(
            "L'IA limite les requêtes (429) : patientez une minute avant de "
            "réessayer."
        )
    if response.status_code >= 400:
        detail = " ".join(response.text.split())[:300]
        raise AIAssistError(
            f"L'IA a répondu {response.status_code} : {detail or 'sans détail.'}"
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise AIAssistError("Réponse illisible de l'IA (JSON attendu).") from exc

    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIAssistError(
            "Réponse inattendue de l'IA (contenu manquant)."
        ) from exc
    if isinstance(content, list):
        # Certains fournisseurs renvoient des blocs de texte.
        content = "".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        )
    return str(content or "")


def _extract_json(text: str) -> dict[str, Any]:
    """Extrait le premier objet JSON d'une réponse, même entourée de texte."""
    cleaned = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.+?)```", cleaned, re.DOTALL)
    if fenced:
        cleaned = fenced.group(1).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end <= start:
        raise AIAssistError("L'IA n'a pas renvoyé de JSON exploitable.")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise AIAssistError("Le JSON renvoyé par l'IA est invalide.") from exc
    if not isinstance(data, dict):
        raise AIAssistError("Le JSON renvoyé par l'IA n'est pas un objet.")
    return data


def _clean_keywords(values: object) -> list[str]:
    """Normalise, dédoublonne et borne une liste de mots-clés proposés."""
    if isinstance(values, str):
        items: list[Any] = [values]
    elif isinstance(values, (list, tuple, set)):
        items = list(values)
    else:
        return []

    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        keyword = " ".join(normalize_text(item).split())
        if len(keyword) < 2 or len(keyword) > MAX_KEYWORD_LENGTH:
            continue
        if keyword in seen:
            continue
        seen.add(keyword)
        result.append(keyword)
        if len(result) >= MAX_KEYWORDS:
            break
    return result


def generate_keywords(
    terms: list[str],
    context: str = "",
    reject: object = (),
    existing: object = (),
) -> dict[str, list[str]]:
    """Demande à l'IA des mots-clés autorisés et interdits pour ces termes.

    Renvoie {"keywords": [...], "reject_keywords": [...]} normalisés.
    Lève AIAssistError si l'assistant n'est pas prêt ou si l'appel échoue.
    """
    if not ready():
        raise AIAssistError(
            "L'assistant IA n'est pas prêt : renseignez l'adresse de l'API et "
            "une clé, ou démarrez un serveur local (Ollama, LM Studio)."
        )

    cleaned_terms = [str(term).strip() for term in terms if str(term).strip()]
    cleaned_terms = cleaned_terms[:MAX_TERMS]
    if not cleaned_terms:
        raise AIAssistError("Aucun terme de recherche à envoyer à l'IA.")

    lines = ["Termes de recherche du profil :"]
    lines += [f"- {term}" for term in cleaned_terms]

    context_text = str(context or "").strip()
    if context_text:
        lines += ["", "Contexte donné par l'utilisateur :", context_text[:600]]

    existing_keywords = _clean_keywords(existing)
    if existing_keywords:
        lines += [
            "",
            "Mots-clés déjà autorisés (ne pas les répéter) :",
            ", ".join(existing_keywords),
        ]

    reject_keywords = _clean_keywords(reject)
    if reject_keywords:
        lines += [
            "",
            "Mots-clés déjà interdits (ne pas les répéter) :",
            ", ".join(reject_keywords),
        ]

    content = _post_chat(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "\n".join(lines)},
        ]
    )
    data = _extract_json(content)
    return {
        "keywords": _clean_keywords(data.get("keywords")),
        "reject_keywords": _clean_keywords(data.get("reject_keywords")),
    }


def test_connection() -> str:
    """Petit appel de vérification ; renvoie la réponse brute du modèle."""
    if not ready():
        raise AIAssistError(
            "Rien à tester pour l'instant : renseignez l'adresse de l'API et "
            "une clé (ou démarrez un serveur local)."
        )
    content = _post_chat(
        [
            {"role": "system", "content": "Réponds uniquement par le mot OK."},
            {"role": "user", "content": "Test de connexion."},
        ],
        json_mode=False,
        max_tokens=20,
    )
    return content.strip()[:80] or "OK"

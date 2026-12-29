"""discord_sender.py — Étape 6 : envoi des nouvelles offres sur Discord.

Fonctionnement :
    - le webhook Discord est lu dans la variable d'environnement
      DISCORD_WEBHOOK_URL, sinon dans le discord_webhook.txt DU PROFIL
      ACTIF (data/profiles/<profil>/). Il n'est jamais écrit dans le code
      ni affiché en entier dans les logs ;
    - seules les offres "nouvelle" et "repostee" (colonne seen_status),
      avec un score >= config.DISCORD_MIN_SCORE, sont envoyées ;
    - les offres sont triées par score et toutes envoyées ;
    - UN MESSAGE PAR OFFRE, avec une pause de config.DISCORD_DELAY_SECONDS
      entre deux messages (limite de débit Discord) ;
    - mise en page : une information par ligne, extrait de description
      (config.DISCORD_DESCRIPTION_MAX_CHARS) suivi d'un lien "Cliquez pour
      voir la suite" quand le texte est tronqué ;
    - le lien de l'annonce est placé dans le message (hors embed) pour que
      Discord génère l'aperçu du site ;
    - en cas d'échec total (réseau, webhook invalide), main.py ne sauvegarde
      pas l'historique : les offres seront retentées au prochain passage.

Appelé par main.py après seen.py.
"""

from __future__ import annotations

import logging
import math
import os
import re
import time

import pandas as pd
import requests

import config
import activity
import filters

logger = logging.getLogger(__name__)

WEBHOOK_ENV_VAR = "DISCORD_WEBHOOK_URL"
WEBHOOK_PREFIXES = (
    "https://discord.com/api/webhooks/",
    "https://discordapp.com/api/webhooks/",
    "https://ptb.discord.com/api/webhooks/",
    "https://canary.discord.com/api/webhooks/",
)
# Identifiant du webhook : segment numérique qui suit /api/webhooks/.
# Seul cet identifiant est journalisé, jamais le jeton qui le suit.
WEBHOOK_ID_PATTERN = re.compile(r"/api/webhooks/(\d{5,})")

SEND_STATUSES = ("nouvelle", "repostee")

# Traduction des types de contrat fournis par JobSpy.
JOB_TYPE_LABELS = {
    "fulltime": "Temps plein",
    "parttime": "Temps partiel",
    "contract": "Contrat / Freelance",
    "temporary": "Intérim",
    "internship": "Stage",
    "alternance": "Alternance",
    "perdiem": "Vacations",
    "other": "Autre",
    "volunteer": "Bénévolat",
}

COLOR_HIGH = 0x2ECC71  # vert : score >= 100
COLOR_MEDIUM = 0x3498DB  # bleu : score >= 50
COLOR_LOW = 0x95A5A6  # gris : score < 50

# Mode de télétravail détecté (filters.remote_mode_of) -> libellé affiché.
REMOTE_LABELS = {
    "full": "Oui",
    "partial": "Partiel",
    "none": "Non",
}

# Noms lisibles des plateformes connues.
SITE_LABELS = {
    "linkedin": "LinkedIn",
    "indeed": "Indeed",
    "glassdoor": "Glassdoor",
    "zip_recruiter": "ZipRecruiter",
    "google": "Google Jobs",
    "hellowork": "HelloWork",
    "wttj": "Welcome to the Jungle",
    "profilculture": "Profil Culture",
    "afjv": "AFJV",
    "apec": "APEC",
    "bayt": "Bayt",
    "naukri": "Naukri",
    "bdjobs": "BDJobs",
    "seek": "Seek",
}

# Score brut correspondant à 100/100 à l'affichage.
# (maximum réaliste : titre ~100 + description plafonnée à 60)
SCORE_DISPLAY_MAX = 160


def webhook_id(url: object) -> str:
    """Identifiant d'un webhook Discord ('…/api/webhooks/<id>/<jeton>').

    Chaîne vide si l'URL n'en contient pas. Le jeton n'est jamais renvoyé.
    """
    match = WEBHOOK_ID_PATTERN.search(str(url or ""))
    return match.group(1) if match else ""


def load_webhook_url() -> str | None:
    """Lit l'URL du webhook (variable d'environnement puis fichier local)."""
    url = os.environ.get(WEBHOOK_ENV_VAR, "").strip()
    source = WEBHOOK_ENV_VAR

    if not url:
        path = config.DISCORD_WEBHOOK_FILE
        if not path.exists():
            return None
        try:
            url = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            logger.error("Discord : lecture impossible de %s (%s).", path, exc)
            return None
        source = path.name

    if not url.startswith(WEBHOOK_PREFIXES):
        logger.error(
            "Discord : %s ne ressemble pas à une URL de webhook valide.", source
        )
        return None

    logger.info(
        "Discord : webhook chargé depuis %s (id %s).",
        source,
        webhook_id(url) or "inconnu",
    )
    return url


def shorten(value: object, limit: int) -> str:
    """Texte court et sûr pour un embed Discord."""
    text = "" if value is None else str(value).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def has_value(value: object) -> bool:
    """True si la valeur est exploitable (pas None, NaN ou chaîne vide)."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    try:
        # Les stubs pandas restreignent isna() aux scalaires, alors qu'à
        # l'exécution pandas accepte n'importe quel objet (listes, etc.).
        return not bool(pd.isna(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return True


def _to_float(value: object) -> float | None:
    """Convertit une valeur exploitable en float, sinon None.

    Gère les nombres (y compris numpy/pandas) ainsi que les scores et
    salaires relus depuis le CSV sous forme de texte ("60.0"). Renvoie None
    pour les valeurs absentes, illisibles, NaN ou infinies.
    """
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value)
        except ValueError:
            return None
    else:
        try:
            number = float(str(value))
        except (TypeError, ValueError):
            return None
    return number if math.isfinite(number) else None


def score_value(value: object) -> int:
    """Score entier exploitable pour l'affichage (0 si absent ou illisible)."""
    number = _to_float(value)
    if number is None:
        return 0
    return int(number)


def format_amount(value: object) -> str:
    """2000.0 -> '2 000'. Renvoie '' si non exploitable."""
    number = _to_float(value)
    if number is None:
        return ""
    return f"{number:,.0f}".replace(",", " ")


def salary_text(row: pd.Series) -> str:
    """Salaire lisible, ou '' si absent."""
    minimum = format_amount(row.get("min_amount"))
    maximum = format_amount(row.get("max_amount"))
    if not minimum and not maximum:
        return ""

    if minimum and maximum and minimum != maximum:
        amount = f"{minimum} – {maximum}"
    else:
        amount = minimum or maximum

    currency = row.get("currency") if has_value(row.get("currency")) else ""
    interval = row.get("interval") if has_value(row.get("interval")) else ""
    label = " ".join(part for part in (amount, currency) if part)
    return f"{label} ({interval})" if interval else label


def contract_text(row: pd.Series) -> str:
    """Traduit job_type ('fulltime, contract'...) en libellés français."""
    raw = row.get("job_type")
    if not has_value(raw):
        return "Non précisé"

    parts = [
        part.strip()
        for part in str(raw).replace("/", ",").split(",")
        if part.strip()
    ]
    labels = [
        JOB_TYPE_LABELS.get(part.lower().replace(" ", ""), part) for part in parts
    ]
    unique = list(dict.fromkeys(labels))
    return ", ".join(unique) if unique else "Non précisé"


def location_text(row: pd.Series) -> str:
    """'Cergy, Île-de-France, France' -> 'Cergy, Île-de-France'."""
    location = row.get("location")
    if not has_value(location):
        return "Non précisé"

    text = re.sub(r",\s*france\s*$", "", str(location).strip(), flags=re.IGNORECASE)
    return shorten(text.strip(), 256) or "Non précisé"


def remote_text(row: pd.Series) -> str:
    """Télétravail : Oui / Non / Partiel / NC.

    La détection est celle du filtre métier (filters.remote_mode_of) : type
    fourni par la plateforme, puis texte de l'annonce, puis indicateur
    `is_remote`. L'affichage reste ainsi cohérent avec les offres retenues.
    """
    return REMOTE_LABELS.get(filters.remote_mode_of(row), "NC")


def source_text(row: pd.Series) -> str:
    """'indeed,linkedin' -> 'Indeed, LinkedIn'."""
    sites = (
        row.get("merged_sites")
        if has_value(row.get("merged_sites"))
        else row.get("site")
    )
    if not has_value(sites):
        return "NC"

    parts = [
        part.strip()
        for part in str(sites).replace("/", ",").split(",")
        if part.strip()
    ]
    labels = [SITE_LABELS.get(part.lower(), part.capitalize()) for part in parts]
    unique = list(dict.fromkeys(labels))
    return ", ".join(unique) if unique else "NC"


def score_display(score: int) -> str:
    """'145 pts' -> '91/100' (base 160, plafonné à 100)."""
    return f"{min(100, round(score * 100 / SCORE_DISPLAY_MAX))}/100"


def description_excerpt(row: pd.Series, limit: int | None = None) -> tuple[str, bool]:
    """Extrait de description nettoyé et tronqué.

    Renvoie (texte, tronqué). Le second booléen sert à savoir s'il faut
    ajouter le lien "Cliquez pour voir la suite".
    """
    limit = limit or config.DISCORD_DESCRIPTION_MAX_CHARS

    description = row.get("description")
    if not isinstance(description, str) or not description.strip():
        return "Non disponible.", False

    text = re.sub(r"<[^>]+>", " ", description)  # balises HTML
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)  # images markdown
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)  # liens -> texte
    text = re.sub(r"[*_#`>]+", " ", text)  # symboles markdown
    text = " ".join(text.split())

    if not text:
        return "Non disponible.", False

    if len(text) > limit:
        return shorten(text, limit), True
    return text, False


def split_text(text: str, limit: int) -> tuple[str, str]:
    """Coupe un texte à une limite, si possible entre deux mots."""
    if len(text) <= limit:
        return text, ""

    cut = text.rfind(" ", 0, limit)
    if cut < limit // 2:
        cut = limit
    return text[:cut].rstrip(), text[cut:].strip()


def build_embeds(row: pd.Series) -> list[dict]:
    """Construit le ou les embeds Discord d'une offre (1 ou 2 selon la longueur).

    Un embed Discord est limité à 4096 caractères : le descriptif est donc
    réparti sur un second embed quand il est long.
    """
    score = score_value(row.get("score"))

    if score >= 100:
        color = COLOR_HIGH
    elif score >= 50:
        color = COLOR_MEDIUM
    else:
        color = COLOR_LOW

    title = shorten(row.get("title"), 240) or "Offre sans titre"
    company = (
        shorten(row.get("company"), 256)
        if has_value(row.get("company"))
        else "Non précisé"
    )
    salary = salary_text(row) or "Non précisé"

    url = row.get("job_url")
    has_url = isinstance(url, str) and url.startswith("http")
    title_line = f"[{title}]({url})" if has_url else title

    info_lines = [
        f"🎯 **Titre** : {title_line}",
        f"🏢 **Entreprise** : {company}",
        f"📍 **Lieu** : {location_text(row)}",
        f"📄 **Contrat** : {contract_text(row)}",
        f"💰 **Salaire** : {shorten(salary, 256)}",
        f"💻 **Télétravail** : {remote_text(row)}",
        f"🌐 **Source** : {source_text(row)}",
        f"⭐ **Score** : {score_display(score)}",
    ]

    # "Descriptif :" reste sur sa propre ligne, le texte commence en dessous.
    prefix = "\n".join(info_lines) + "\n📝 **Descriptif** :\n"
    first_limit = max(500, 4096 - len(prefix) - 10)

    excerpt, truncated = description_excerpt(row)
    if truncated and has_url:
        excerpt = f"{excerpt} [Cliquez pour voir la suite]({url})"

    first_chunk, rest = split_text(excerpt, first_limit)

    footer_parts = ["JobSpy"]
    profile = str(getattr(config, "PROFILE_NAME", "") or "").strip()
    if profile:
        footer_parts.append(f"profil {profile}")
    if has_value(row.get("date_posted")):
        footer_parts.append(f"publiée le {shorten(row.get('date_posted'), 32)}")

    embeds: list[dict] = [
        {
            "description": prefix + first_chunk,
            "color": color,
            "footer": {"text": " · ".join(footer_parts)},
        }
    ]
    if rest:
        embeds.append({"description": rest, "color": color})

    return embeds


def _candidates(jobs: pd.DataFrame) -> pd.DataFrame:
    """Offres éligibles à l'envoi (statut + score), triées par score."""
    if jobs.empty or "seen_status" not in jobs.columns:
        return jobs.iloc[0:0].copy()

    selected = jobs[jobs["seen_status"].isin(SEND_STATUSES)]

    if "score" in selected.columns:
        selected = selected[selected["score"] >= config.DISCORD_MIN_SCORE]
        selected = selected.sort_values("score", ascending=False, kind="stable")

    return selected


def select_new_jobs(jobs: pd.DataFrame) -> pd.DataFrame:
    """Filtre les offres à envoyer (nouvelles/repostées, score minimum)."""
    return _candidates(jobs).copy()


def post_payload(webhook_url: str, payload: dict) -> bool:
    """Envoie un payload au webhook. Gère une fois l'erreur 429 (rate limit)."""
    for attempt in (1, 2):
        try:
            response = requests.post(webhook_url, json=payload, timeout=15)
        except requests.RequestException as exc:
            logger.error("Discord : erreur réseau (%s).", exc)
            return False

        if response.status_code == 429:
            delay = 2.0
            try:
                delay = float(response.json().get("retry_after", 2.0))
            except (ValueError, AttributeError, TypeError):
                pass
            delay = min(max(delay, 1.0), 30.0)
            logger.warning(
                "Discord : limite de débit atteinte, nouvel essai dans %.1f s.",
                delay,
            )
            if attempt == 1:
                time.sleep(delay)
                continue
            logger.error("Discord : toujours limité après le nouvel essai.")
            return False

        if response.status_code >= 300:
            logger.error(
                "Discord : HTTP %s — %s", response.status_code, response.text[:300]
            )
            return False

        return True

    return False


def send_test_message(message: str = "Hello from GalliJobs Search") -> bool:
    """Envoie un message de test simple sur le webhook du profil actif."""
    webhook_url = load_webhook_url()
    if not webhook_url:
        logger.error(
            "Discord : aucun webhook configuré (fichier %s ou variable %s).",
            config.DISCORD_WEBHOOK_FILE.name,
            WEBHOOK_ENV_VAR,
        )
        return False

    payload = {"content": message}
    success = post_payload(webhook_url, payload)
    logger.info("Discord : message de test %s.", "envoyé" if success else "non envoyé")
    return success


def send_new_jobs(jobs: pd.DataFrame) -> tuple[bool, int, int]:
    """Envoie les nouvelles offres, une par message Discord.

    Renvoie (succès, envoyées, échecs). Le succès vaut True s'il n'y avait
    rien à envoyer, si tout est parti, ou si au moins un message est parti
    (dans ce dernier cas l'historique est sauvegardé : les échecs restent
    visibles dans jobs_filtered.csv mais ne seront pas renvoyés).
    """
    webhook_url = load_webhook_url()
    if not webhook_url:
        logger.warning(
            "Discord : aucun webhook configuré, rien n'est envoyé "
            "(le suivi des offres continue)."
        )
        return True, 0, 0

    candidates = _candidates(jobs)
    status_count = (
        int(jobs["seen_status"].isin(SEND_STATUSES).sum())
        if "seen_status" in jobs.columns
        else 0
    )
    score_count = (
        int(
            (
                jobs["seen_status"].isin(SEND_STATUSES)
                & (jobs["score"] >= config.DISCORD_MIN_SCORE)
            ).sum()
        )
        if {"seen_status", "score"}.issubset(jobs.columns)
        else status_count
    )
    logger.info(
        "Discord : %s offre(s) suivie(s) | nouvelle/repostée=%s | "
        "score >= %s=%s | candidate(s)=%s",
        len(jobs),
        status_count,
        config.DISCORD_MIN_SCORE,
        score_count,
        len(candidates),
    )
    if candidates.empty:
        logger.info("Discord : aucune nouvelle offre à envoyer.")
        return True, 0, 0

    delay = max(0.0, config.DISCORD_DELAY_SECONDS)

    sent = 0
    failed = 0

    for position, (_, row) in enumerate(candidates.iterrows(), start=1):
        payload: dict = {"embeds": build_embeds(row)}

        content_parts: list[str] = []
        url = row.get("job_url")
        if isinstance(url, str) and url.startswith("http"):
            content_parts.append(f"🔗 Annonce {url}")
        if content_parts:
            payload["content"] = "\n".join(content_parts)

        if post_payload(webhook_url, payload):
            sent += 1
            title = str(row.get("title") or "Sans titre").strip()
            company = str(row.get("company") or "").strip()
            summary = f"Annonce envoyée à Discord : {title}"
            if company:
                summary += f" — {company}"
            activity.record(
                "INFO",
                "discord",
                summary,
                "\n".join(
                    part
                    for part in (
                        summary,
                        str(row.get("location") or "").strip(),
                        str(row.get("job_url") or "").strip(),
                    )
                    if part
                ),
                profile=config.PROFILE_NAME,
            )
        else:
            failed += 1
            logger.error(
                "Discord : offre non envoyée | %r | %r",
                row.get("title"),
                row.get("company"),
            )

        if position < len(candidates):
            time.sleep(delay)

    logger.info(
        "Discord : %s offre(s) envoyée(s), %s échec(s).",
        sent,
        failed,
    )

    return (sent > 0 or failed == 0), sent, failed

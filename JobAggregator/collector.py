"""collector.py — Étape 1 : collecte des offres avec JobSpy.

Ce module ne fait qu'une chose : interroger les sites et renvoyer un
DataFrame pandas contenant les offres brutes.

Il ne filtre pas et ne score pas : c'est le rôle de filters.py et
scoring.py (étapes suivantes).

Appelé par main.py.
"""

from __future__ import annotations

import json
import logging
import random
import re
import time

import pandas as pd
import requests
from bs4 import BeautifulSoup
from jobspy import scrape_jobs
from jobspy.model import DescriptionFormat, JobPost, Site
from jobspy.util import description_fields

import config
import custom_sources
import linkedin_probe
from dedup import normalize_text

logger = logging.getLogger(__name__)

LINKEDIN_FALLBACK_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    ),
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
    "Referer": "https://www.linkedin.com/jobs/",
}

# Fiche « invitée » : renvoie le bloc « À propos de l'offre d'emploi » sans
# passer par la page complète (qui répond très souvent 429).
LINKEDIN_GUEST_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
LINKEDIN_JOB_ID = re.compile(r"(?:/jobs/view/|currentJobId=)(?:[^/?#]*?-)?(\d{5,})")
# LinkedIn limite fortement les requêtes : on réessaie après ces attentes.
LINKEDIN_RETRY_WAITS = (6, 15)
# Statuts renvoyés quand LinkedIn bloque temporairement l'adresse IP.
LINKEDIN_BLOCKED_STATUSES = {429, 999}
# Espacement minimal entre deux fiches (le délai de recherche peut être plus court).
LINKEDIN_MIN_DELAY = 5.0
# Nombre d'offres bloquées d'affilée avant d'abandonner pour ce passage.
LINKEDIN_MAX_FAILURES = 2

# Un 429/999 peut survenir au milieu d'une recherche : JobSpy conserve les
# résultats déjà récupérés. On ne coupe donc pas le site pour les termes
# suivants ; on regroupe seulement les messages pour ne pas polluer le journal.
_RATE_LIMIT_REPORTED: set[str] = set()
_RATE_LIMIT_COUNTS: dict[str, int] = {}
_RATE_LIMIT_PATTERN = re.compile(
    r"\b(?:429|999)\b|too many requests|rate.?limit|limite les requêtes",
    re.IGNORECASE,
)

# Un délai dépassé sur les fiches détaillées (curl 28) touche souvent plusieurs
# offres du même site : un seul avertissement par passage suffit, avec le
# nombre de fiches concernées.
_TIMEOUT_PATTERN = re.compile(r"curl: \(28\)|\btimed out\b", re.IGNORECASE)
_TIMEOUT_REPORTED: set[str] = set()
_TIMEOUT_COUNTS: dict[str, int] = {}

_SITE_NAMES = {
    "linkedin": "LinkedIn",
    "indeed": "Indeed",
    "glassdoor": "Glassdoor",
    "hellowork": "HelloWork",
    "zip_recruiter": "ZipRecruiter",
    "wttj": "WTTJ",
    "profilculture": "Profil Culture",
    "afjv": "AFJV",
    "apec": "APEC",
    "jooble": "Jooble",
    "artstation": "ArtStation",
}

_LINKEDIN_SESSION: requests.Session | None = None

# Colonnes produites par JobSpy + notre colonne de traçabilité.
RAW_COLUMNS = list(JobPost.model_fields) + ["search_term"]

# Noms de sites acceptés par JobSpy ("linkedin", "indeed", "glassdoor", ...).
VALID_SITES = {site.value for site in Site} | set(config.CUSTOM_SITES)


def _site_name(site: str) -> str:
    """Nom lisible d'un site pour les messages du journal."""
    return _SITE_NAMES.get(site, site.replace("_", " ").title())


def _is_rate_limit_message(message: object) -> bool:
    """Vrai si un message JobSpy décrit un blocage temporaire (429/999)."""
    return bool(_RATE_LIMIT_PATTERN.search(str(message or "")))


def _reset_rate_limit_state() -> None:
    """Réinitialise le regroupement des messages au début d'un passage."""
    _RATE_LIMIT_REPORTED.clear()
    _RATE_LIMIT_COUNTS.clear()
    _TIMEOUT_REPORTED.clear()
    _TIMEOUT_COUNTS.clear()


def _report_rate_limit(site: str, details: object) -> None:
    """Signale une limitation une seule fois par site et par passage.

    On continue volontairement les autres termes : JobSpy peut avoir récupéré
    des résultats partiels avant le 429, et le terme suivant peut réussir.
    """
    _RATE_LIMIT_COUNTS[site] = _RATE_LIMIT_COUNTS.get(site, 0) + 1
    if site in _RATE_LIMIT_REPORTED:
        logger.debug(
            "Requêtes limitées déjà signalées | site=%s | %s", site, details
        )
        return

    _RATE_LIMIT_REPORTED.add(site)
    logger.warning(
        "%s : requêtes limitées (429). La collecte passe aux autres sites "
        "et aux termes suivants ; les résultats partiels déjà récupérés sont "
        "conservés. Réessayez plus tard ou réduisez les termes si le blocage "
        "persiste.\n%s",
        _site_name(site),
        details,
    )


def _report_jobspy_errors(site: str, errors: dict[str, object]) -> None:
    """Résume les erreurs JobSpy sans répéter trois fois le même 429."""
    if not errors:
        return
    if any(_is_rate_limit_message(message) for message in errors.values()):
        _report_rate_limit(site, errors)
        return
    if any(_is_timeout_message(message) for message in errors.values()):
        _report_timeout(site, errors)
        return
    logger.warning("Erreurs JobSpy | site=%s | %s", site, errors)


def _is_timeout_message(message: object) -> bool:
    """Vrai si un message JobSpy décrit un délai réseau dépassé."""
    return bool(_TIMEOUT_PATTERN.search(str(message or "")))


def _report_timeout(site: str, details: object) -> None:
    """Regroupe les délais dépassés d'un site en un seul avertissement.

    Le détail complet reste dans le journal (niveau WARNING) une seule fois :
    les fiches suivantes du même site n'ajoutent qu'une ligne de débogage.
    """
    _TIMEOUT_COUNTS[site] = _TIMEOUT_COUNTS.get(site, 0) + 1
    if site in _TIMEOUT_REPORTED:
        logger.debug("Délai dépassé déjà signalé | site=%s | %s", site, details)
        return

    _TIMEOUT_REPORTED.add(site)
    logger.warning(
        "%s : fiches non téléchargées (délai dépassé). La collecte continue "
        "avec les autres offres ; les descriptions manquantes sont ignorées "
        "pour ces fiches.\n%s",
        _site_name(site),
        details,
    )


def _report_jobspy_warnings(
    site_name: str, messages: list[object] | tuple[object, ...] | None
) -> None:
    """Regroupe les avertissements 429 et les délais dépassés."""
    for message in messages or []:
        if _is_rate_limit_message(message):
            _report_rate_limit(site_name, message)
        elif _is_timeout_message(message):
            _report_timeout(site_name, message)
        else:
            logger.warning("Avertissement JobSpy | %s | %s", site_name, message)


def collect_for_query(
    site: str,
    search_term: str,
    results_wanted: int,
) -> pd.DataFrame:
    """Lance UNE recherche JobSpy sur UN site et renvoie les offres trouvées.

    On appelle JobSpy site par site (et non avec la liste complète) pour
    qu'une panne d'un site (Glassdoor par exemple) ne fasse pas échouer
    toute la collecte. Les descriptions complètes sont toujours demandées
    pour les sites qui les exposent.
    """
    if site not in VALID_SITES:
        logger.error(
            "Site inconnu : %r. Valeurs possibles : %s",
            site,
            ", ".join(sorted(VALID_SITES)),
        )
        return pd.DataFrame()

    fetch_descriptions = site in config.FETCH_DESCRIPTIONS_SITES
    if site == "linkedin":
        # Plafond LinkedIn : 10 résultats = une seule page, donc pas de 2e
        # requête de pagination (celle qui déclenche souvent le 429).
        linkedin_limit = int(getattr(config, "LINKEDIN_RESULTS_WANTED", 0) or 0)
        if linkedin_limit > 0:
            results_wanted = min(int(results_wanted), linkedin_limit)

    if site in config.CUSTOM_SITES:
        logger.info(
            "Collecte | source=%s | recherche=%r | demandées=%s | descriptions=%s",
            site,
            search_term,
            results_wanted,
            "oui" if fetch_descriptions else "non",
        )
        start = time.perf_counter()
        try:
            jobs = custom_sources.collect(
                site=site,
                search_term=search_term,
                results_wanted=results_wanted,
                fetch_descriptions=fetch_descriptions,
            )
        except Exception:
            logger.exception(
                "Échec de la collecte | source=%s | recherche=%r", site, search_term
            )
            return pd.DataFrame()

        logger.info(
            "Collecte terminée | source=%s | %r | %s offre(s) en %.1f s",
            site,
            search_term,
            len(jobs),
            time.perf_counter() - start,
        )
        return jobs

    logger.info(
        "Collecte | site=%s | recherche=%r | demandées=%s | descriptions=%s",
        site,
        search_term,
        results_wanted,
        "oui" if fetch_descriptions else "non",
    )
    start = time.perf_counter()
    probe = linkedin_probe.start_query(search_term) if site == "linkedin" else None
    jobs = pd.DataFrame()
    blocked = False
    failed = False

    try:
        try:
            jobs = scrape_jobs(
                site_name=[site],
                search_term=search_term,
                location=config.LOCATION,
                distance=config.DISTANCE_KM,
                results_wanted=results_wanted,
                hours_old=config.HOURS_OLD,
                country_indeed=config.COUNTRY_INDEED,
                # False = aucun filtre : on garde le télétravail ET le présentiel.
                is_remote=False,
                fetch_description=fetch_descriptions,
                description_format=config.DESCRIPTION_FORMAT,
                proxies=config.PROXIES or None,
                verbose=config.VERBOSE_JOBSPY,
            )
        except Exception:
            logger.exception(
                "Échec de la collecte | site=%s | recherche=%r", site, search_term
            )
            failed = True
            return jobs

        duration = time.perf_counter() - start

        # JobSpy indique dans df.attrs les erreurs/avertissements rencontrés.
        errors = jobs.attrs.get("errors", {})
        if errors:
            _report_jobspy_errors(site, errors)
            blocked = any(
                _is_rate_limit_message(message) for message in errors.values()
            )

        warnings = jobs.attrs.get("warnings", {})
        for site_name, messages in warnings.items():
            _report_jobspy_warnings(site_name, messages)

        logger.info(
            "Collecte terminée | site=%s | %r | %s offre(s) en %.1f s",
            site,
            search_term,
            len(jobs),
            duration,
        )
        return jobs
    finally:
        # Statistiques de limitation LinkedIn (tentatives HTTP, 429, délais).
        if probe is not None:
            probe.finish(offers=len(jobs), blocked=blocked, error=failed)


def _is_blank_description(value: object) -> bool:
    """True si la description est absente ou vide."""
    return not isinstance(value, str) or not value.strip()


def _linkedin_session() -> requests.Session:
    """Session HTTP partagée (les cookies LinkedIn réduisent les blocages)."""
    global _LINKEDIN_SESSION
    if _LINKEDIN_SESSION is None:
        session = requests.Session()
        session.headers.update(LINKEDIN_FALLBACK_HEADERS)
        _LINKEDIN_SESSION = session
    return _LINKEDIN_SESSION


def _linkedin_job_id(job_url: str) -> str:
    """Identifiant LinkedIn d'une offre (…/jobs/view/<id> ou ?currentJobId=<id>)."""
    match = LINKEDIN_JOB_ID.search(job_url or "")
    return match.group(1) if match else ""


def _format_description(html: str) -> str:
    """Convertit un bloc HTML en description selon le format configuré."""
    if not html.strip():
        return ""
    try:
        description_format = DescriptionFormat(config.DESCRIPTION_FORMAT)
    except ValueError:
        description_format = DescriptionFormat.MARKDOWN
    fields = description_fields(html, description_format)
    description = fields.get("description")
    if not isinstance(description, str):
        return ""
    # Nettoyage : espaces en fin de ligne et lignes vides en trop.
    lines = [line.rstrip() for line in description.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _linkedin_description_html(markup: str) -> str:
    """Extrait le bloc « À propos de l'offre d'emploi » d'une fiche LinkedIn."""
    soup = BeautifulSoup(markup, "html.parser")

    # 1. Structure actuelle : ce div contient le texte complet de la section
    #    « À propos de l'offre d'emploi » (celui que déplie « Voir plus »).
    for class_name in ("show-more-less-html__markup", "description__text"):
        content = soup.find("div", class_=class_name)
        if content is not None and content.get_text(strip=True):
            content.attrs.clear()
            return str(content)

    # 2. Repli : données structurées JobPosting (JSON-LD), propres et complètes.
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or script.get_text() or "")
        except (TypeError, ValueError):
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict) or item.get("@type") != "JobPosting":
                continue
            description = item.get("description")
            if isinstance(description, str) and description.strip():
                return description

    # 3. Dernier repli : le div qui suit le titre « À propos de l'offre d'emploi ».
    heading = soup.find(
        lambda tag: tag.name in ("h2", "h3")
        and "propos de l" in tag.get_text(" ", strip=True).lower()
    )
    if heading is not None:
        content = heading.find_next_sibling("div")
        if content is not None and len(content.get_text(strip=True)) > 40:
            content.attrs.clear()
            return str(content)

    return ""


def _linkedin_criteria(markup: str) -> dict[str, str]:
    """Critères affichés sur une fiche LinkedIn (libellé normalisé -> valeur).

    La fiche invitée expose « Niveau hiérarchique », « Type d'emploi »,
    « Secteurs » sous forme de liste. Les libellés sont normalisés
    (minuscules, sans accents) pour être reconnus en français comme en
    anglais (« Type d'emploi » / « Employment type »).
    """
    soup = BeautifulSoup(markup, "html.parser")
    criteria: dict[str, str] = {}
    for item in soup.select("li.description__job-criteria-item"):
        label = item.find("h3")
        value = item.find("span")
        if label is None or value is None:
            continue
        key = normalize_text(label.get_text(" ", strip=True))
        text = " ".join(value.get_text(" ", strip=True).split())
        if key and text:
            criteria[key] = text
    return criteria


# Libellés « Type d'emploi » d'une fiche LinkedIn -> valeurs job_type.
# LinkedIn combine parfois deux contrats dans un seul libellé
# (« Stage / Alternance », « Contrat / Freelance ») : toutes les familles
# reconnues sont renvoyées, séparées par une virgule, pour que le filtre
# accepte l'offre dès que l'une d'elles est autorisée.
LINKEDIN_EMPLOYMENT_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("internship", ("stage", "stagiaire", "internship", "intern")),
    ("alternance", ("alternance", "apprenti", "apprentissage", "apprenticeship")),
    ("temporary", ("interim", "interimaire", "temporary", "travail temporaire")),
    ("freelance", ("freelance", "independant", "auto entrepreneur")),
    ("contract", ("cdd", "contract", "contrat", "contrat a duree determinee")),
    ("fulltime", ("cdi", "permanent", "temps plein", "full time", "fulltime")),
    ("parttime", ("temps partiel", "part time", "parttime", "mi temps")),
    ("volunteer", ("benevolat", "volontariat", "service civique", "volunteer")),
)


def _linkedin_employment_types(label: object) -> str | None:
    """Valeurs job_type d'un libellé LinkedIn : « Temps plein » -> fulltime.

    Un libellé combiné renvoie toutes ses familles :
    « Stage / Alternance » -> « internship, alternance ».
    """
    text = normalize_text(label)
    if not text:
        return None
    values = [
        job_type
        for job_type, keywords in LINKEDIN_EMPLOYMENT_TYPES
        if any(
            re.search(rf"\b{re.escape(keyword)}\b", text) for keyword in keywords
        )
    ]
    return ", ".join(values) or None


def _linkedin_job_type(criteria: dict[str, str]) -> str | None:
    """Type d'offre déduit du critère « Type d'emploi » de la fiche.

    « Stage / Alternance » -> stage et alternance, « Temps plein » -> temps
    plein, « Contrat / Freelance » -> contrat et freelance, « Intérim » ->
    intérim. La fiche ne donne ni salaire ni télétravail : ces deux
    informations sont déduites de la description quand elle les cite
    explicitement.
    """
    for label, value in criteria.items():
        if "emploi" not in label and "employment" not in label:
            continue
        return _linkedin_employment_types(value)
    return None


def _fetch_linkedin_details(job_url: str) -> tuple[dict[str, object], bool]:
    """Récupère une fiche LinkedIn : description et critères (contrat).

    Renvoie (champs, bloqué) : les champs contiennent « description » quand
    elle a été trouvée et « job_type » quand la fiche affiche un type
    d'emploi. « bloqué » vaut True quand LinkedIn a répondu 429/999 malgré
    les tentatives, pour arrêter la série d'appels.
    """
    job_id = _linkedin_job_id(job_url)
    urls = [job_url]
    if job_id:
        urls.insert(0, LINKEDIN_GUEST_URL.format(job_id=job_id))

    session = _linkedin_session()
    rate_limited = False

    for url in urls:
        rate_limited = False
        for attempt, wait in enumerate((0, *LINKEDIN_RETRY_WAITS)):
            if wait:
                time.sleep(wait)
            try:
                response = session.get(url, timeout=20, allow_redirects=True)
            except requests.RequestException as exc:
                logger.warning(
                    "LinkedIn : description inaccessible | %s | %s", url, exc
                )
                break

            status = response.status_code
            if status in LINKEDIN_BLOCKED_STATUSES:
                rate_limited = True
                logger.debug(
                    "LinkedIn : HTTP %s sur %s (tentative %s/%s)",
                    status,
                    url,
                    attempt + 1,
                    len(LINKEDIN_RETRY_WAITS) + 1,
                )
                continue

            rate_limited = False
            if status != 200:
                logger.warning(
                    "LinkedIn : description inaccessible | %s | HTTP %s", url, status
                )
                break

            fields: dict[str, object] = {}
            description = _format_description(_linkedin_description_html(response.text))
            if description:
                fields["description"] = description
            job_type = _linkedin_job_type(_linkedin_criteria(response.text))
            if job_type:
                fields["job_type"] = job_type
            if fields:
                return fields, False
            logger.debug("LinkedIn : description introuvable dans la page | %s", url)
            break

        if rate_limited:
            # La page complète est servie par le même hôte : inutile d'insister.
            break

    if rate_limited:
        # Le résumé est écrit une seule fois par enrich_missing_descriptions() :
        # inutile d'ajouter une ligne d'activité pour chaque fiche.
        logger.debug(
            "LinkedIn : requêtes limitées (429/999) | %s | fiche %s",
            job_url,
            job_id or "inconnue",
        )
    return {}, rate_limited


def _blank_value(value: object) -> bool:
    """True si une cellule est vide (None, NaN ou chaîne blanche)."""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    try:
        return bool(pd.isna(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


# Colonnes que l'enrichissement LinkedIn peut être amené à écrire.
LINKEDIN_FILL_COLUMNS = (
    "job_type",
    "work_from_home_type",
    "min_amount",
    "max_amount",
    "currency",
    "interval",
    "salary_source",
)


def _as_object_columns(jobs: pd.DataFrame, columns: tuple[str, ...]) -> None:
    """Passe des colonnes en texte pour pouvoir y écrire sans perte.

    Une colonne entièrement vide arrive souvent en float (NaN) depuis
    pandas : y écrire « internship » lèverait une erreur de type.
    """
    for column in columns:
        if column in jobs.columns and jobs[column].dtype != object:
            jobs[column] = jobs[column].astype("object")


def _fill_linkedin_fields(
    jobs: pd.DataFrame, index: object, fields: dict[str, object]
) -> None:
    """Complète les champs vides d'une offre LinkedIn (contrat, télétravail).

    La fiche invitée donne le type d'emploi (« Type d'emploi ») ; le
    télétravail et le salaire, absents de la fiche, sont déduits de la
    description quand elle les cite explicitement.
    """
    _as_object_columns(jobs, LINKEDIN_FILL_COLUMNS)
    if "job_type" in jobs.columns and _blank_value(jobs.at[index, "job_type"]):
        job_type = fields.get("job_type")
        if job_type:
            jobs.at[index, "job_type"] = job_type

    description = str(fields.get("description") or "")
    if not description:
        return

    if "work_from_home_type" in jobs.columns and _blank_value(
        jobs.at[index, "work_from_home_type"]
    ):
        _, wfh = custom_sources._remote_from_text(description)
        if wfh:
            jobs.at[index, "work_from_home_type"] = wfh

    salary_columns = {"min_amount", "max_amount"} & set(jobs.columns)
    if not salary_columns:
        return
    if not all(_blank_value(jobs.at[index, column]) for column in salary_columns):
        return
    minimum, maximum, currency, interval = custom_sources.salary_from_text(description)
    if minimum is None and maximum is None:
        return
    jobs.at[index, "min_amount"] = minimum
    jobs.at[index, "max_amount"] = maximum
    if "currency" in jobs.columns:
        jobs.at[index, "currency"] = currency
    if "interval" in jobs.columns:
        jobs.at[index, "interval"] = interval
    if "salary_source" in jobs.columns:
        jobs.at[index, "salary_source"] = "linkedin"


def enrich_missing_descriptions(jobs: pd.DataFrame) -> pd.DataFrame:
    """Complète les offres LinkedIn : description, contrat, salaire, télétravail.

    JobSpy n'est pas utilisé pour LinkedIn car ses appels de détail sont
    souvent bloqués par des 429, et ses résultats ne portent ni type de
    contrat, ni salaire, ni télétravail. Ce fallback intervient après le
    filtrage, donc uniquement sur les offres réellement retenues : il
    interroge la fiche « invitée » (bloc « À propos de l'offre d'emploi » et
    critères « Type d'emploi ») en espaçant les requêtes, réessaie quelques
    fois puis abandonne si LinkedIn limite l'IP. La description récupérée
    sert aussi à déduire le télétravail et le salaire quand ils y sont cités
    explicitement.

    Comme ces informations arrivent après le filtrage métier, main.py rejoue
    le filtre derrière cette étape : un stage ou un intérim dont le contrat
    n'est connu que par la description est écarté avant l'envoi.
    """
    if jobs.empty or "description" not in jobs.columns:
        return jobs

    missing = (
        jobs["site"].astype(str).str.lower().eq("linkedin")
        & jobs["description"].map(_is_blank_description)
    )
    indexes = list(jobs.index[missing])
    if not indexes:
        return jobs

    logger.info(
        "LinkedIn : %s description(s) manquante(s), tentative de récupération...",
        len(indexes),
    )
    result = jobs.copy()
    _as_object_columns(result, ("description", *LINKEDIN_FILL_COLUMNS))
    delay = max(0.0, float(config.SEARCH_DELAY_SECONDS), LINKEDIN_MIN_DELAY)
    recovered = 0
    blocked_streak = 0

    for position, index in enumerate(indexes):
        if position and delay:
            time.sleep(delay)
        url = result.at[index, "job_url"]
        if not isinstance(url, str) or not url.startswith("http"):
            continue
        fields, rate_limited = _fetch_linkedin_details(url)
        if fields:
            _fill_linkedin_fields(result, index, fields)
        description = str(fields.get("description") or "")
        if description:
            result.at[index, "description"] = description
            recovered += 1
            blocked_streak = 0
            continue
        blocked_streak = blocked_streak + 1 if rate_limited else 0
        if blocked_streak >= LINKEDIN_MAX_FAILURES:
            logger.warning(
                "LinkedIn : requêtes limitées, %s description(s) abandonnée(s) "
                "pour ce passage. Réessayez plus tard.",
                len(indexes) - recovered,
            )
            break

    logger.info(
        "LinkedIn : %s/%s description(s) récupérée(s).", recovered, len(indexes)
    )
    return result


def remove_within_run_duplicates(jobs: pd.DataFrame) -> pd.DataFrame:
    """Supprime les doublons créés par nos recherches multiples.

    Attention : ce n'est PAS la déduplication entre plateformes (étape 2).
    On enlève seulement les offres déjà présentes à l'identique :
    même site + même URL = même offre (elle apparaît si le poste ressort
    dans plusieurs de nos termes de recherche).
    """
    before = len(jobs)
    jobs = jobs.drop_duplicates(subset=["site", "job_url"], keep="first")
    removed = before - len(jobs)
    logger.info(
        "Doublons internes supprimés : %s | offres restantes : %s", removed, len(jobs)
    )
    return jobs.reset_index(drop=True)


def collect_all(
    sites: list[str],
    terms: list[str],
    results_wanted: int,
) -> pd.DataFrame:
    """Collecte sur tous les sites pour tous les termes, puis assemble le tout.

    L'ordre des termes et des sites est aléatoire (sauf si
    ``RANDOMIZE_QUERY_ORDER`` est désactivé) : LinkedIn n'est pas
    systématiquement interrogé en premier, et les délais varient légèrement
    autour de ``SEARCH_DELAY_SECONDS`` avec une pause supplémentaire avant
    LinkedIn. Un 429 sur un site ne bloque pas le passage : on continue avec
    les autres sites et les termes suivants.
    """
    frames: list[pd.DataFrame] = []
    _reset_rate_limit_state()
    linkedin_probe.begin_run(config.PROFILE_NAME)

    base_delay = max(0.0, float(config.SEARCH_DELAY_SECONDS))
    jitter = min(
        max(float(getattr(config, "SEARCH_DELAY_JITTER", 0.0) or 0.0), 0.0),
        1.0,
    )
    randomize = bool(getattr(config, "RANDOMIZE_QUERY_ORDER", False))
    extra_min = max(0.0, float(getattr(config, "LINKEDIN_EXTRA_DELAY_MIN", 0.0) or 0.0))
    extra_max = max(0.0, float(getattr(config, "LINKEDIN_EXTRA_DELAY_MAX", 0.0) or 0.0))
    linkedin_pause = (min(extra_min, extra_max), max(extra_min, extra_max))

    terms_order = list(terms)
    if randomize:
        random.shuffle(terms_order)
        logger.debug("Ordre des termes : %s", terms_order)

    if base_delay:
        logger.info(
            "Pause de %.1f s entre deux requêtes (variation aléatoire ±%d %%, "
            "pause supplémentaire avant LinkedIn).",
            base_delay,
            int(round(jitter * 100)),
        )

    first_query = True
    for search_term in terms_order:
        sites_order = list(sites)
        if randomize:
            random.shuffle(sites_order)
        for site in sites_order:
            if not first_query and base_delay:
                pause = base_delay * random.uniform(1 - jitter, 1 + jitter)
                if site == "linkedin":
                    pause += random.uniform(*linkedin_pause)
                if pause > 0:
                    time.sleep(pause)
            first_query = False
            jobs = collect_for_query(
                site=site,
                search_term=search_term,
                results_wanted=results_wanted,
            )
            if jobs.empty:
                continue

            # On ajoute le terme de recherche pour savoir d'où vient l'offre.
            jobs = jobs.copy()
            jobs["search_term"] = search_term
            frames.append(jobs)

    if _RATE_LIMIT_COUNTS:
        logger.info(
            "Requêtes limitées (429) pendant la collecte : %s. "
            "Les résultats partiels éventuels ont été conservés.",
            ", ".join(
                f"{_site_name(site)}={count}"
                for site, count in sorted(_RATE_LIMIT_COUNTS.items())
            ),
        )

    if _TIMEOUT_COUNTS:
        logger.info(
            "Fiches non téléchargées (délai dépassé) pendant la collecte : %s.",
            ", ".join(
                f"{_site_name(site)}={count}"
                for site, count in sorted(_TIMEOUT_COUNTS.items())
            ),
        )

    if not frames:
        logger.warning(
            "Aucune offre collectée. Vérifiez la connexion réseau ou les sites demandés."
        )
        return pd.DataFrame(columns=RAW_COLUMNS)

    all_jobs = pd.concat(frames, ignore_index=True)
    logger.info("%s offre(s) brute(s) avant nettoyage.", len(all_jobs))

    all_jobs = remove_within_run_duplicates(all_jobs)

    # Tri lisible : les offres les plus récentes d'abord.
    return all_jobs.sort_values(
        by=["date_posted", "site"],
        ascending=[False, True],
        na_position="last",
    ).reset_index(drop=True)

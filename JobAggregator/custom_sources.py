"""custom_sources.py — sources hors JobSpy.

Sources prises en charge :
    - wttj           : Welcome to the Jungle (Algolia public) ;
    - profilculture  : Profil Culture (pages HTML + fiches) ;
    - afjv           : AFJV (flux RSS + fiches) ;
    - apec           : APEC (API JSON rechercheOffre, cookie navigateur) ;
    - jooble         : Jooble France (navigateur réel) ;
    - francetravail  : France Travail (API Offres d'emploi v2, OAuth2) ;
    - artstation     : ArtStation Jobs (API publique JSON).

Chaque fonction renvoie un DataFrame avec les mêmes colonnes que JobSpy
(ou un sous-ensemble : pandas complète les colonnes manquantes lors du
concat). Le filtrage métier, la distance et le scoring restent inchangés.

Appelé par collector.py.
"""

from __future__ import annotations

import atexit
import html as html_lib
import json
import logging
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urljoin, urlparse
from xml.etree import ElementTree

import pandas as pd
import requests
from bs4 import BeautifulSoup

try:  # curl_cffi vient avec python-jobspy ; secours requests s'il manque.
    from curl_cffi import requests as curl_requests
except ImportError:  # pragma: no cover - dépend de l'installation
    curl_requests = None

import config
from dedup import normalize_text

logger = logging.getLogger(__name__)

_APEC_HTTP_ERRORS: tuple[type[BaseException], ...] = (requests.RequestException,)
if curl_requests is not None:
    _APEC_HTTP_ERRORS = (requests.RequestException, curl_requests.RequestsError)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.7",
}

OUTPUT_COLUMNS = [
    "id",
    "site",
    "job_url",
    "job_url_direct",
    "title",
    "company",
    "location",
    "date_posted",
    "job_type",
    "salary_source",
    "interval",
    "min_amount",
    "max_amount",
    "currency",
    "is_remote",
    "description",
    "company_logo",
    "company_url",
    "work_from_home_type",
]


def _cutoff_date() -> date:
    return (datetime.now(timezone.utc) - timedelta(hours=config.HOURS_OLD)).date()


def _parse_iso_date(value: object) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None


def _parse_french_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    for pattern in ("%d/%m/%y", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def _keep_date(value: date | None, cutoff: date | None = None) -> bool:
    if value is None:
        return True
    return value >= (cutoff or _cutoff_date())


def _clean_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    soup = BeautifulSoup(html_lib.unescape(value), "html.parser")
    text = soup.get_text("\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _join_nonempty(parts: list[object], separator: str = "\n\n") -> str:
    return separator.join(str(part).strip() for part in parts if str(part).strip())


def _format_location(city: object, region: object = None, country: object = None) -> str:
    values = [
        str(value).strip()
        for value in (city, region, country)
        if str(value or "").strip()
    ]
    return ", ".join(dict.fromkeys(values))


def _request(url: str, **kwargs) -> requests.Response:
    headers = {**HEADERS, **kwargs.pop("headers", {})}
    return requests.get(url, headers=headers, timeout=20, **kwargs)


def _contract_job_type(label: object) -> str | None:
    """Convertit un libellé de contrat en valeur JobType de JobSpy."""
    text = normalize_text(label)
    if not text:
        return None
    if "stage" in text or "internship" in text:
        return "internship"
    if "alternance" in text or "apprentissage" in text or "apprenticeship" in text:
        return "contract"
    if any(word in text for word in ("freelance", "prestation", "independant")):
        return "contract"
    if "cdd" in text or "contract" in text:
        return "contract"
    if "cdi" in text or "permanent" in text or "full time" in text or "temps plein" in text:
        return "fulltime"
    if "partiel" in text or "part time" in text or "temps partiel" in text:
        return "parttime"
    if "interim" in text or "temporaire" in text or "temporary" in text:
        return "temporary"
    if any(word in text for word in ("service civique", "volontariat", "benevol")):
        return "volunteer"
    return "other"


def _remote_from_text(*values: object) -> tuple[bool | None, str | None]:
    """Détecte full remote / hybride dans un texte libre."""
    text = normalize_text(" ".join(str(value) for value in values if value))
    if not text:
        return None, None
    if any(
        marker in text
        for marker in (
            "100 teletravail",
            "teletravail complet",
            "teletravail total",
            "full remote",
            "remote complet",
            "full teletravail",
        )
    ):
        return True, "Remote"
    if any(
        marker in text
        for marker in (
            "teletravail partiel",
            "remote partiel",
            "partial remote",
            "mix teletravail",
            "hybride",
            "hybrid",
        )
    ):
        return False, "Hybride"
    return None, None


def _stem(word: str) -> str:
    """Réduit un pluriel simple (artists -> artist, 3ds -> 3d)."""
    return word[:-1] if len(word) > 2 and word.endswith("s") else word


def _matches_search_term(text: object, search_term: str) -> bool:
    """True si tous les mots du terme sont présents (mots entiers normalisés)."""
    tokens = {_stem(token) for token in normalize_text(search_term).split()}
    if not tokens:
        return True
    words = {_stem(word) for word in normalize_text(text).split()}
    return tokens <= words


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=OUTPUT_COLUMNS)


def _to_frame(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return _empty()
    return pd.DataFrame(rows)

# ---------------------------------------------------------------------------
# Welcome to the Jungle — Algolia public
# ---------------------------------------------------------------------------
WTTJ_HEADERS = {
    "x-algolia-application-id": config.WTTJ_ALGOLIA_APP_ID,
    "x-algolia-api-key": config.WTTJ_ALGOLIA_API_KEY,
    "Content-Type": "application/json",
    "Referer": "https://www.welcometothejungle.com/",
    "Origin": "https://www.welcometothejungle.com",
}
WTTJ_URL = (
    f"https://{config.WTTJ_ALGOLIA_APP_ID.lower()}-dsn.algolia.net"
    f"/1/indexes/{config.WTTJ_ALGOLIA_INDEX}/query"
)


def _wttj_remote(value: object) -> tuple[bool | None, str | None]:
    remote = str(value or "").strip().lower()
    if remote in {"full", "fulltime", "full_time", "remote", "full_remote"}:
        return True, "Remote"
    if remote in {"partial", "punctual", "hybrid", "partiel"}:
        return False, "Hybride"
    if remote == "no":
        return False, "Non"
    return None, None


def _wttj_row(hit: dict) -> dict | None:
    title = str(hit.get("name") or "").strip()
    organization = hit.get("organization") or {}
    company = str(organization.get("name") or "").strip()
    slug = str(hit.get("slug") or "").strip()
    org_slug = str(organization.get("slug") or "").strip()
    if not title or not slug or not org_slug:
        return None

    offices = hit.get("offices") or []
    if isinstance(offices, list) and offices and isinstance(offices[0], dict):
        office = next(
            (
                item
                for item in offices
                if isinstance(item, dict) and item.get("country_code") == "FR"
            ),
            offices[0],
        )
    elif isinstance(offices, dict):
        office = offices
    else:
        office = {}
    location = _format_location(
        office.get("city"),
        office.get("local_state") or office.get("state"),
        office.get("country"),
    )

    remote, wfh = _wttj_remote(hit.get("remote"))
    contract = str(hit.get("contract_type") or "")
    missions = hit.get("key_missions") or []
    if isinstance(missions, str):
        missions = [missions]
    description = _join_nonempty(
        [
            _clean_text(hit.get("summary")),
            _clean_text(hit.get("profile")),
            "\n".join(f"- {_clean_text(item)}" for item in missions),
        ]
    )

    salary_min = hit.get("salary_yearly_minimum")
    if salary_min is None:
        salary_min = hit.get("salary_minimum")
    salary_max = hit.get("salary_maximum")
    interval = str(hit.get("salary_period") or "").lower() or None
    logo = organization.get("logo") or {}

    return {
        "id": str(hit.get("reference") or slug),
        "site": "wttj",
        "job_url": (
            f"https://www.welcometothejungle.com/fr/companies/{org_slug}"
            f"/jobs/{slug}"
        ),
        "job_url_direct": None,
        "title": title,
        "company": company or None,
        "location": location or None,
        "date_posted": _parse_iso_date(hit.get("published_at")),
        "job_type": _contract_job_type(contract),
        "salary_source": "wttj",
        "interval": interval,
        "min_amount": salary_min,
        "max_amount": salary_max,
        "currency": hit.get("salary_currency"),
        "is_remote": remote,
        "description": description or None,
        "company_logo": logo.get("url") if isinstance(logo, dict) else None,
        "company_url": (
            f"https://www.welcometothejungle.com/fr/companies/{org_slug}"
            if org_slug
            else None
        ),
        "work_from_home_type": wfh,
    }


def _collect_wttj(
    search_term: str, results_wanted: int, fetch_descriptions: bool
) -> pd.DataFrame:
    body = {
        "query": search_term,
        "hitsPerPage": min(max(int(results_wanted), 1), 100),
    }
    if config.WTTJ_FILTER_COUNTRY:
        body["filters"] = config.WTTJ_FILTER_COUNTRY

    try:
        response = requests.post(
            WTTJ_URL, json=body, headers={**HEADERS, **WTTJ_HEADERS}, timeout=20
        )
        response.raise_for_status()
        hits = response.json().get("hits") or []
    except (requests.RequestException, ValueError) as exc:
        logger.warning("WTTJ : collecte impossible (%s)", exc)
        return _empty()

    rows = []
    for hit in hits:
        row = _wttj_row(hit)
        if row is None or not _keep_date(row["date_posted"]):
            continue
        rows.append(row)

    logger.info("WTTJ : %s offre(s) retenue(s) pour %r", len(rows), search_term)
    return _to_frame(rows)


# ---------------------------------------------------------------------------
# AFJV — flux RSS + fiches
# ---------------------------------------------------------------------------
_AFJV_CACHE: tuple[float, list[dict]] | None = None
_AFJV_LIST_CACHE: tuple[float, list[dict]] | None = None
_AFJV_DETAIL_CACHE: dict[str, dict] = {}
_AFJV_CACHE_SECONDS = 300


def _afjv_rss_items() -> list[dict]:
    global _AFJV_CACHE
    if _AFJV_CACHE and time.time() - _AFJV_CACHE[0] < _AFJV_CACHE_SECONDS:
        return _AFJV_CACHE[1]

    try:
        response = _request(config.AFJV_RSS_URL)
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)
    except (requests.RequestException, ElementTree.ParseError) as exc:
        logger.warning("AFJV : flux RSS indisponible (%s)", exc)
        return []

    items = []
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not title or not link:
            continue
        description = _clean_text(item.findtext("description"))
        published = None
        raw_date = item.findtext("pubDate")
        if raw_date:
            try:
                published = parsedate_to_datetime(raw_date).date()
            except (TypeError, ValueError):
                published = None
        categories = [
            (category.text or "").strip()
            for category in item.findall("category")
            if (category.text or "").strip()
        ]
        if not _keep_date(published):
            continue
        items.append(
            {
                "title": title,
                "link": link,
                "description": description,
                "published": published,
                "categories": categories,
            }
        )

    _AFJV_CACHE = (time.time(), items)
    return items


def _afjv_list_items() -> list[dict]:
    """Complète le RSS avec la page métier (offres un peu plus anciennes)."""
    global _AFJV_LIST_CACHE
    if (
        _AFJV_LIST_CACHE
        and time.time() - _AFJV_LIST_CACHE[0] < _AFJV_CACHE_SECONDS
    ):
        return _AFJV_LIST_CACHE[1]

    try:
        response = _request(config.AFJV_LIST_URL)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
    except requests.RequestException as exc:
        logger.warning("AFJV : page métier indisponible (%s)", exc)
        return []

    items = []
    for section in soup.select("section[data-ref]"):
        link_tag = section.select_one("a.emp_pos")
        if not link_tag:
            continue
        title = link_tag.get_text(" ", strip=True)
        link = urljoin(config.AFJV_LIST_URL, link_tag.get("href") or "")
        company_tag = section.select_one(".empt_soc")
        location_tag = section.select_one(".emp_vil")
        contract_tag = section.select_one(".emp_cat")
        date_tag = section.select_one(".emp_dat")

        published = None
        if date_tag and date_tag.get("data-ts"):
            try:
                published = datetime.fromtimestamp(
                    int(date_tag["data-ts"]), timezone.utc
                ).date()
            except (TypeError, ValueError, OSError):
                published = None
        if published is None and date_tag:
            published = _parse_french_date(date_tag.get_text(" ", strip=True))
        if not _keep_date(published):
            continue

        company = company_tag.get_text(" ", strip=True) if company_tag else ""
        location = location_tag.get_text(" ", strip=True) if location_tag else ""
        contract = contract_tag.get_text(" ", strip=True) if contract_tag else ""
        description = (
            f"{company} recrute un(e) {title}. Poste basé à {location}"
        ).strip()

        items.append(
            {
                "title": title,
                "link": link,
                "description": description,
                "published": published,
                "categories": [contract] if contract else [],
            }
        )

    _AFJV_LIST_CACHE = (time.time(), items)
    return items


def _afjv_items() -> list[dict]:
    combined: dict[str, dict] = {}
    for item in _afjv_rss_items():
        combined[item["link"]] = item
    for item in _afjv_list_items():
        combined.setdefault(item["link"], item)
    return list(combined.values())


def _afjv_detail(url: str) -> dict:
    if url in _AFJV_DETAIL_CACHE:
        return _AFJV_DETAIL_CACHE[url]

    try:
        response = _request(url)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
    except requests.RequestException as exc:
        logger.debug("AFJV : fiche illisible %s (%s)", url, exc)
        return {}

    title_tag = soup.select_one("h1.ann_pos")
    title = title_tag.get_text(" ", strip=True) if title_tag else ""

    company = ""
    address = soup.select_one(".ann_adr")
    if address:
        lines = [
            line.strip()
            for line in address.get_text("\n", strip=True).splitlines()
            if line.strip()
        ]
        company = lines[0] if lines else ""

    contract = ""
    location = ""
    location_tag = soup.select_one(".ann_vil")
    if location_tag:
        contract_tag = location_tag.select_one(".fl")
        if contract_tag:
            contract = contract_tag.get_text(" ", strip=True).split("•")[-1].strip()
            contract_tag.extract()
        location = location_tag.get_text(" ", strip=True).strip(" •")

    posted = None
    reference = soup.select_one(".ann_res")
    if reference:
        match = re.search(
            r"Postée le\s*:\s*(\d{2}\.\d{2}\.\d{4})",
            reference.get_text(" ", strip=True),
        )
        if match:
            try:
                posted = datetime.strptime(match.group(1), "%d.%m.%Y").date()
            except ValueError:
                posted = None

    description = _join_nonempty(
        [
            _clean_text(node.get_text("\n", strip=True))
            for node in (
                soup.select_one("#job_description"),
                soup.select_one("#profile_required"),
                soup.select_one("#more_info"),
                soup.select_one("#apropos"),
            )
            if node
        ]
    )

    detail = {
        "title": title,
        "company": company,
        "location": location,
        "contract": contract,
        "posted": posted,
        "description": description,
    }
    _AFJV_DETAIL_CACHE[url] = detail
    return detail




def _afjv_rss_company(description: str) -> str:
    match = re.match(r"(.+?)\s+recrute\b", description, flags=re.IGNORECASE)
    return match.group(1).strip() if match else ""


def _afjv_rss_location(description: str) -> str:
    match = re.search(
        r"(?:Poste\s+bas[ée]\s+[àa]|Lieu\s*:)\s*([^.<]+)",
        description,
        flags=re.IGNORECASE,
    )
    return match.group(1).strip() if match else ""


def _afjv_row(item: dict, fetch_descriptions: bool) -> dict | None:
    detail = _afjv_detail(item["link"]) if fetch_descriptions else {}
    title = detail.get("title") or item["title"]
    description = detail.get("description") or item["description"]
    company = detail.get("company") or _afjv_rss_company(item["description"])
    location = detail.get("location") or _afjv_rss_location(item["description"])

    contract = detail.get("contract") or ""
    if not contract:
        for category in item["categories"]:
            if _contract_job_type(category) not in (None, "other"):
                contract = category
                break

    remote, wfh = _remote_from_text(title, location, description)
    location_text = normalize_text(location)
    if location_text in {"teletravail", "remote"} or (
        "teletravail" in location_text and "partiel" not in location_text
    ):
        remote, wfh = True, "Remote"

    return {
        "id": item["link"],
        "site": "afjv",
        "job_url": item["link"],
        "job_url_direct": None,
        "title": title,
        "company": company or None,
        "location": location or None,
        "date_posted": detail.get("posted") or item["published"],
        "job_type": _contract_job_type(contract),
        "salary_source": None,
        "interval": None,
        "min_amount": None,
        "max_amount": None,
        "currency": None,
        "is_remote": remote,
        "description": description or None,
        "company_logo": None,
        "company_url": None,
        "work_from_home_type": wfh,
    }


def _collect_afjv(
    search_term: str, results_wanted: int, fetch_descriptions: bool
) -> pd.DataFrame:
    items = _afjv_items()
    matched = [
        item
        for item in items
        if _matches_search_term(
            f"{item['title']} {item['description']}", search_term
        )
    ]
    rows = []
    for item in matched[: max(int(results_wanted), 1)]:
        row = _afjv_row(item, fetch_descriptions)
        if row:
            rows.append(row)
    logger.info(
        "AFJV : %s offre(s) correspondant à %r (%s dans le flux)",
        len(rows),
        search_term,
        len(items),
    )
    return _to_frame(rows)


# ---------------------------------------------------------------------------
# Profil Culture — listes HTML + fiches
# ---------------------------------------------------------------------------
_PC_BASE = "https://www.profilculture.com/annonce/index/liste"
_PC_CACHE: tuple[float, list[dict]] | None = None
_PC_DETAIL_CACHE: dict[str, dict] = {}
_PC_CACHE_SECONDS = 300


def _pc_card(link_tag) -> dict | None:
    article = link_tag.find("article")
    if not article:
        return None
    title_tag = article.select_one(".heading h6")
    title = title_tag.get_text(" ", strip=True) if title_tag else ""
    if not title:
        return None

    entity = article.select(".entity small")
    company = entity[0].get_text(" ", strip=True) if entity else ""
    location = entity[1].get_text(" ", strip=True) if len(entity) > 1 else ""

    contract = ""
    about = article.select(".about > div")
    if about:
        for span in about[0].select("span"):
            text = span.get_text(" ", strip=True)
            if _contract_job_type(text) not in (None, "other"):
                contract = text
                break

    posted = None
    if about:
        date_tags = about[-1].select("span")
        if date_tags:
            posted = _parse_french_date(date_tags[-1].get_text(" ", strip=True))

    return {
        "url": urljoin(_PC_BASE, link_tag.get("href") or ""),
        "title": title,
        "company": company,
        "location": location,
        "contract": contract,
        "posted": posted,
    }


def _pc_recent_cards() -> list[dict]:
    global _PC_CACHE
    if _PC_CACHE and time.time() - _PC_CACHE[0] < _PC_CACHE_SECONDS:
        return _PC_CACHE[1]

    cutoff = _cutoff_date()
    cards: dict[str, dict] = {}
    for page in range(1, max(int(config.PROFILCULTURE_MAX_PAGES), 1) + 1):
        url = _PC_BASE if page == 1 else f"{_PC_BASE}/page/{page}"
        try:
            response = _request(url)
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
        except requests.RequestException as exc:
            logger.warning("Profil Culture : page %s illisible (%s)", page, exc)
            break

        page_cards = []
        for link_tag in soup.select("a.link_offre"):
            card = _pc_card(link_tag)
            if card:
                page_cards.append(card)
        if not page_cards:
            break

        for card in page_cards:
            if _keep_date(card["posted"], cutoff):
                cards[card["url"]] = card

        dated = [card["posted"] for card in page_cards if card["posted"]]
        if dated and max(dated) < cutoff:
            break
        if page > 1:
            time.sleep(0.2)

    result = list(cards.values())
    _PC_CACHE = (time.time(), result)
    logger.info("Profil Culture : %s offre(s) récente(s)", len(result))
    return result


def _pc_detail(url: str) -> dict:
    if url in _PC_DETAIL_CACHE:
        return _PC_DETAIL_CACHE[url]

    try:
        response = _request(url)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
    except requests.RequestException as exc:
        logger.debug("Profil Culture : fiche illisible %s (%s)", url, exc)
        return {}

    parts: list[str] = []
    for selector in (
        "h4.desc_ets",
        "h4.desc_poste",
        "h4.desc_profil",
        "h4.info_compl",
        "h4.renum",
    ):
        for heading in soup.select(selector):
            section = heading.find_parent("section")
            if not section:
                continue
            text = _clean_text(section.get_text("\n", strip=True))
            if text and text not in parts:
                parts.append(text)
    description = _join_nonempty(parts)

    min_amount = max_amount = None
    salary_node = soup.select_one("h4.renum")
    if salary_node:
        salary_section = salary_node.find_parent("section")
        salary_text = (
            salary_section.get_text(" ", strip=True) if salary_section else ""
        )
        amounts = re.findall(r"(\d[\d\s]*[,.]\d{2})", salary_text)
        values = []
        for amount in amounts[:2]:
            try:
                values.append(float(amount.replace(" ", "").replace(",", ".")))
            except ValueError:
                continue
        if values:
            min_amount = values[0]
            max_amount = values[1] if len(values) > 1 else None

    logo = soup.select_one(".logo_etab img")
    detail = {
        "description": description,
        "min_amount": min_amount,
        "max_amount": max_amount,
        "currency": "EUR" if min_amount is not None else None,
        "interval": "yearly" if min_amount is not None else None,
        "company_logo": logo.get("src") if logo else None,
    }
    _PC_DETAIL_CACHE[url] = detail
    return detail


def _pc_row(card: dict, fetch_descriptions: bool) -> dict:
    detail = _pc_detail(card["url"]) if fetch_descriptions else {}
    description = detail.get("description") or _join_nonempty(
        [card["title"], card["company"], card["location"], card["contract"]],
        " | ",
    )

    remote, wfh = _remote_from_text(
        card["title"], card["location"], card["contract"], description
    )
    location_text = normalize_text(card["location"])
    if location_text in {"teletravail", "remote"}:
        remote, wfh = True, "Remote"

    return {
        "id": card["url"],
        "site": "profilculture",
        "job_url": card["url"],
        "job_url_direct": None,
        "title": card["title"],
        "company": card["company"] or None,
        "location": card["location"] or None,
        "date_posted": card["posted"],
        "job_type": _contract_job_type(card["contract"]),
        "salary_source": "profilculture",
        "interval": detail.get("interval"),
        "min_amount": detail.get("min_amount"),
        "max_amount": detail.get("max_amount"),
        "currency": detail.get("currency"),
        "is_remote": remote,
        "description": description or None,
        "company_logo": detail.get("company_logo"),
        "company_url": None,
        "work_from_home_type": wfh,
    }


# ---------------------------------------------------------------------------
# APEC — API JSON publique
# ---------------------------------------------------------------------------
_APEC_DISABLED = False
_APEC_CONTRACTS = {
    101887: "contract",   # CDD
    101888: "fulltime",   # CDI
    597171: "internship", # stage
    101930: "temporary",  # intérim
    20053: "contract",    # alternance
    101889: "temporary",
    597141: "fulltime",
    597137: "contract",
    597138: "contract",
    597139: "contract",
    597140: "contract",
    102458: "other",
    102459: "other",
}
_APEC_TELETRAVAIL_NON = 20949


def _apec_credentials() -> tuple[str, str]:
    """Cookie et User-Agent APEC : environnement > fichier > config.

    Accepte un cookie brut (« datadome=…; mogobiz_uuid=… ») ou un bloc
    d'en-têtes copié depuis DevTools (« Cookie: … », « User-Agent: … »).
    """
    raw = os.environ.get("APEC_COOKIE", "").strip()
    if not raw:
        try:
            raw = config.APEC_COOKIE_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            raw = ""
    if not raw:
        raw = str(config.APEC_COOKIE or "").strip()

    cookie = ""
    user_agent = ""
    for line in raw.splitlines():
        text = line.strip()
        if not text:
            continue
        lower = text.lower()
        if lower.startswith("cookie:"):
            cookie = text.split(":", 1)[1].strip()
        elif lower.startswith("user-agent:"):
            user_agent = text.split(":", 1)[1].strip()
        elif "=" in text and ":" not in text.split("=", 1)[0]:
            cookie = f"{cookie}; {text}".strip("; ")

    if not cookie and not user_agent:
        cookie = " ".join(raw.split())
        if cookie.lower().startswith("cookie:"):
            cookie = cookie.split(":", 1)[1].strip()

    user_agent = (
        os.environ.get("APEC_USER_AGENT", "").strip()
        or user_agent
        or str(config.APEC_USER_AGENT or "").strip()
    )
    return cookie, user_agent


def _apec_session(cookie: str, user_agent: str) -> Any:
    """Session HTTP imitant Chrome (curl_cffi) avec les cookies APEC fournis."""
    headers = {
        **HEADERS,
        "Content-Type": "application/json;charset=UTF-8",
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://www.apec.fr",
        "Referer": "https://www.apec.fr/candidat/recherche-emploi.html/emploi",
    }
    if user_agent:
        headers["User-Agent"] = user_agent

    if curl_requests is not None:
        # Empreinte TLS de Chrome : DataDome la contrôle autant que les cookies.
        session = curl_requests.Session(impersonate="chrome")
    else:  # pragma: no cover - python-jobspy installe curl_cffi
        session = requests.Session()
    session.headers.update(headers)

    for part in cookie.split(";"):
        name, _, value = part.partition("=")
        name = name.strip()
        if not name:
            continue
        session.cookies.set(
            name, value.strip().strip('"'), domain=".apec.fr", path="/"
        )
    return session


def _apec_cookie_hint(has_cookie: bool) -> str:
    """Message d'aide affiché quand APEC refuse la requête."""
    try:
        path = config.APEC_COOKIE_FILE.relative_to(config.BASE_DIR)
    except ValueError:
        path = config.APEC_COOKIE_FILE
    if has_cookie:
        return (
            "Le cookie fourni a expiré ou ne correspond pas à ce navigateur : "
            f"recollez-le dans « {path} » (ou le champ Cookie APEC des "
            "réglages), puis relancez la collecte. Si le blocage persiste, "
            "renseignez APEC_USER_AGENT avec le User-Agent exact de votre "
            "navigateur (DevTools → Réseau)."
        )
    return (
        "Pour l'activer : ouvrez https://www.apec.fr dans votre navigateur, "
        "validez le captcha, puis collez l'en-tête Cookie d'une requête "
        f"/cms/webservices/... dans « {path} » (ou le champ Cookie APEC "
        "des réglages)."
    )


def _apec_row(offre: dict) -> dict | None:
    title = str(offre.get("intitule") or "").strip()
    number = str(offre.get("numeroOffre") or "").strip()
    if not title or not number:
        return None

    location = str(offre.get("lieuTexte") or "").strip()
    description = _clean_text(offre.get("texteOffre"))
    remote, wfh = _remote_from_text(title, location, description)
    teletravail_code = offre.get("idNomTeletravail")
    try:
        teletravail_code = int(teletravail_code)
    except (TypeError, ValueError):
        pass
    if remote is None and teletravail_code not in (None, _APEC_TELETRAVAIL_NON):
        # APEC ne distingue pas toujours total/partiel : on reste prudent
        # (la distance s'applique) sauf si le texte dit explicitement
        # "100 % télétravail" / "full remote".
        wfh = "Hybride"

    company = str(offre.get("nomCommercial") or "").strip()
    if offre.get("offreConfidentielle"):
        company = company or "Confidentiel"

    contract_code = offre.get("typeContrat")
    try:
        contract_code = int(contract_code)
    except (TypeError, ValueError):
        pass

    return {
        "id": str(offre.get("id") or number),
        "site": "apec",
        "job_url": (
            "https://www.apec.fr/candidat/recherche-emploi.html/emploi"
            f"/detail-offre/{number}"
        ),
        "job_url_direct": None,
        "title": title,
        "company": company or None,
        "location": location or None,
        "date_posted": _parse_iso_date(
            offre.get("datePublication") or offre.get("dateValidation")
        ),
        "job_type": _APEC_CONTRACTS.get(contract_code, "other"),
        "salary_source": "apec" if offre.get("salaireTexte") else None,
        "interval": None,
        "min_amount": None,
        "max_amount": None,
        "currency": None,
        "is_remote": remote,
        "description": description or None,
        "company_logo": None,
        "company_url": None,
        "work_from_home_type": wfh,
    }


# ---------------------------------------------------------------------------
# APEC — navigateur réel (DataDome)
# ---------------------------------------------------------------------------
# DataDome lie le cookie datadome à l'IP et à l'empreinte TLS/HTTP du
# navigateur. Un cookie copié dans requests/curl_cffi est donc refusé (403),
# même avec le bon User-Agent. Un vrai Edge en fenêtre est accepté ; headless
# est détecté. On garde un profil persistant pour conserver le cookie entre les
# collectes et on interroge l'API depuis le contexte JavaScript de la page.
_APEC_BROWSER_LOCK = threading.Lock()
_APEC_BROWSER_STATE: dict[str, Any] = {
    "playwright": None,
    "context": None,
    "page": None,
    "ready": False,
}
_APEC_BROWSER_WARNED = False
_APEC_BROWSER_UNAVAILABLE = False
_APEC_BROWSER_JS = """
async (payload) => {
  const response = await fetch('https://www.apec.fr/cms/webservices/rechercheOffre', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json;charset=UTF-8',
      'Accept': 'application/json, text/plain, */*'
    },
    credentials: 'include',
    body: JSON.stringify(payload)
  });
  const text = await response.text();
  return {status: response.status, text: text};
}
"""

# Une seule instance Playwright synchrone pour tout le processus. APEC et
# Jooble utilisent ensuite chacun leur contexte/profil : cela évite l'erreur
# « Playwright Sync API inside the asyncio loop » quand les deux sources sont
# sélectionnées dans la même collecte.
_BROWSER_PLAYWRIGHT: Any = None
_BROWSER_PLAYWRIGHT_LOCK = threading.Lock()


def _shared_playwright() -> Any:
    """Démarre Playwright une seule fois et renvoie l'instance partagée."""
    global _BROWSER_PLAYWRIGHT
    with _BROWSER_PLAYWRIGHT_LOCK:
        if _BROWSER_PLAYWRIGHT is not None:
            return _BROWSER_PLAYWRIGHT
        from playwright.sync_api import sync_playwright

        _BROWSER_PLAYWRIGHT = sync_playwright().start()
        return _BROWSER_PLAYWRIGHT


def _stop_shared_playwright() -> None:
    """Arrête l'instance Playwright partagée à la fin du processus."""
    global _BROWSER_PLAYWRIGHT
    playwright = _BROWSER_PLAYWRIGHT
    _BROWSER_PLAYWRIGHT = None
    if playwright is not None:
        try:
            playwright.stop()
        except Exception:  # noqa: BLE001 - arrêt au mieux
            pass


atexit.register(_stop_shared_playwright)


# ---------------------------------------------------------------------------
# Fenêtre du navigateur — collecte silencieuse
# ---------------------------------------------------------------------------
# DataDome (APEC) et Cloudflare (Jooble) refusent les navigateurs headless : on
# garde donc un vrai Edge « headful », mais sa fenêtre est placée hors de
# l'écran pour que la collecte n'affiche rien. Les drapeaux anti-throttling
# évitent que Chromium ralentisse une fenêtre masquée ou minimisée (sinon les
# attentes Playwright peuvent expirer).
BROWSER_OFFSCREEN_LEFT = -32000
BROWSER_OFFSCREEN_TOP = -32000
BROWSER_WINDOW_WIDTH = 1280
BROWSER_WINDOW_HEIGHT = 900


def _browser_silent_mode(prefix: str) -> bool:
    """Fenêtre hors écran ? (``<PREFIX>_BROWSER_SILENT``, True par défaut)."""
    raw = os.environ.get(f"{prefix}_BROWSER_SILENT", "").strip().lower()
    if raw in {"0", "false", "no", "off"}:
        return False
    if raw in {"1", "true", "yes", "on"}:
        return True
    return bool(getattr(config, f"{prefix}_BROWSER_SILENT", True))


def _browser_launch_args(headless: bool, silent: bool) -> list[str]:
    """Arguments Chromium communs, fenêtre déjà hors écran si silencieux."""
    args = [
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
        "--start-minimized",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--disable-backgrounding-occluded-windows",
    ]
    if not headless and silent:
        args.extend(
            [
                f"--window-position={BROWSER_OFFSCREEN_LEFT},{BROWSER_OFFSCREEN_TOP}",
                f"--window-size={BROWSER_WINDOW_WIDTH},{BROWSER_WINDOW_HEIGHT}",
            ]
        )
    return args


def _move_browser_window_offscreen(context: Any, page: Any) -> None:
    """Déplace la fenêtre Edge hors de l'écran (sans passer en headless).

    Certaines versions d'Edge ignorent ``--start-minimized`` et restaurent la
    position enregistrée dans le profil : on force la position via CDP.
    Ne lève jamais.
    """
    try:
        session = context.new_cdp_session(page)
    except Exception:  # noqa: BLE001 - CDP indisponible
        logger.debug("Navigateur : CDP indisponible, fenêtre non déplacée.")
        return
    try:
        window_id = session.send("Browser.getWindowForTarget")["windowId"]
        # Un état « normal » est nécessaire avant de fixer la position.
        session.send(
            "Browser.setWindowBounds",
            {"windowId": window_id, "bounds": {"windowState": "normal"}},
        )
        session.send(
            "Browser.setWindowBounds",
            {
                "windowId": window_id,
                "bounds": {
                    "left": BROWSER_OFFSCREEN_LEFT,
                    "top": BROWSER_OFFSCREEN_TOP,
                    "width": BROWSER_WINDOW_WIDTH,
                    "height": BROWSER_WINDOW_HEIGHT,
                },
            },
        )
    except Exception as exc:  # noqa: BLE001 - dépend de la version du navigateur
        logger.debug("Navigateur : déplacement hors écran impossible (%s).", exc)
    finally:
        try:
            session.detach()
        except Exception:  # noqa: BLE001 - session déjà fermée
            pass


def _apec_browser_enabled() -> bool:
    """Mode navigateur APEC (config, surchargeable par APEC_USE_BROWSER)."""
    raw = os.environ.get("APEC_USE_BROWSER", "").strip().lower()
    if raw in {"0", "false", "no", "off"}:
        return False
    if raw in {"1", "true", "yes", "on"}:
        return True
    return bool(getattr(config, "APEC_USE_BROWSER", True))


def _apec_browser_close_locked() -> None:
    """Ferme le contexte Playwright (appelé avec le verrou)."""
    context = _APEC_BROWSER_STATE.get("context")
    _APEC_BROWSER_STATE.update(
        playwright=None, context=None, page=None, ready=False
    )
    if context is not None:
        try:
            context.close()
        except Exception:  # noqa: BLE001 - fermeture au mieux
            pass


def close_apec_browser() -> None:
    """Ferme la fenêtre Edge APEC si elle est ouverte (no-op sinon)."""
    with _APEC_BROWSER_LOCK:
        _apec_browser_close_locked()


atexit.register(close_apec_browser)


def _apec_browser_start_locked() -> Any:
    """Démarre Edge (profil persistant) et renvoie la page, ou None."""
    global _APEC_BROWSER_WARNED, _APEC_BROWSER_UNAVAILABLE
    if _APEC_BROWSER_UNAVAILABLE:
        return None
    page = _APEC_BROWSER_STATE.get("page")
    if page is not None:
        try:
            if not page.is_closed():
                return page
        except Exception:  # noqa: BLE001 - page invalide, on recrée
            pass

    _apec_browser_close_locked()
    try:
        playwright = _shared_playwright()
    except ImportError:
        if not _APEC_BROWSER_WARNED:
            logger.warning(
                "APEC : mode navigateur indisponible (playwright n'est pas "
                "installé). Installez-le avec « pip install playwright », ou "
                "utilisez le cookie APEC en mode HTTP. Repli HTTP."
            )
            _APEC_BROWSER_WARNED = True
        _APEC_BROWSER_UNAVAILABLE = True
        return None
    except Exception as exc:  # noqa: BLE001 - instance Playwright indisponible
        logger.warning("APEC : Playwright indisponible (%s). Repli HTTP.", exc)
        _APEC_BROWSER_UNAVAILABLE = True
        return None

    profile = Path(
        getattr(
            config,
            "APEC_BROWSER_PROFILE",
            config.DATA_DIR / "apec_browser_profile",
        )
    )
    context = None
    headless = bool(getattr(config, "APEC_BROWSER_HEADLESS", False))
    silent = _browser_silent_mode("APEC")
    try:
        profile.mkdir(parents=True, exist_ok=True)
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            channel=str(getattr(config, "APEC_BROWSER_CHANNEL", "msedge")),
            headless=headless,
            locale="fr-FR",
            timezone_id="Europe/Paris",
            args=_browser_launch_args(headless, silent),
        )
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', "
            "{get: () => undefined});"
        )
        page = context.pages[0] if context.pages else context.new_page()
        if not headless and silent:
            # Collecte silencieuse : la fenêtre est déplacée hors de l'écran.
            _move_browser_window_offscreen(context, page)
        timeout = max(int(getattr(config, "APEC_BROWSER_TIMEOUT", 60)), 15)
        page.set_default_timeout(timeout * 1000)
        _APEC_BROWSER_STATE.update(
            playwright=playwright, context=context, page=page, ready=False
        )
        logger.info(
            "APEC : navigateur Edge prêt (profil %s%s).",
            profile,
            ", fenêtre hors écran" if silent and not headless else "",
        )
        return page
    except Exception as exc:  # noqa: BLE001 - dépend du navigateur installé
        if context is not None:
            try:
                context.close()
            except Exception:  # noqa: BLE001
                pass
        if not _APEC_BROWSER_WARNED:
            logger.warning(
                "APEC : impossible de démarrer Edge (%s). Vérifiez que "
                "Microsoft Edge est installé, ou utilisez le cookie APEC en "
                "mode HTTP. Repli HTTP.",
                exc,
            )
            _APEC_BROWSER_WARNED = True
        _APEC_BROWSER_UNAVAILABLE = True
        return None


def _apec_browser_prepare_locked(page: Any) -> bool:
    """Charge une page APEC et attend que DataDome la laisse passer."""
    if _APEC_BROWSER_STATE.get("ready") and str(page.url).startswith(
        "https://www.apec.fr"
    ):
        return True

    timeout = max(int(getattr(config, "APEC_BROWSER_TIMEOUT", 60)), 15)
    url = "https://www.apec.fr/candidat/recherche-emploi.html/emploi"
    for _ in range(2):
        try:
            response = page.goto(
                url, wait_until="domcontentloaded", timeout=timeout * 1000
            )
        except Exception as exc:  # noqa: BLE001 - navigation interrompue
            logger.warning("APEC : chargement de la page impossible (%s).", exc)
            response = None
        if response is not None and response.status == 200:
            page.wait_for_timeout(1500)
            _APEC_BROWSER_STATE["ready"] = True
            return True
        page.wait_for_timeout(2000)

    # Dernière chance : la page a pu aboutir après une redirection DataDome.
    try:
        title = page.title().lower()
        body = page.locator("body").inner_text(timeout=5000)[:4000].lower()
        if "apec" in title and "captcha" not in body:
            _APEC_BROWSER_STATE["ready"] = True
            return True
    except Exception:  # noqa: BLE001 - page fermée ou sans body
        pass
    return False


def _apec_browser_search(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Exécute la recherche APEC dans Edge ; None si le navigateur échoue."""
    global _APEC_DISABLED
    with _APEC_BROWSER_LOCK:
        page = _apec_browser_start_locked()
        if page is None:
            return None
        try:
            if not _apec_browser_prepare_locked(page):
                logger.warning(
                    "APEC : DataDome bloque aussi Edge. Relancez la collecte "
                    "avec APEC_BROWSER_SILENT=0 pour afficher la fenêtre, "
                    "validez le captcha si demandé, puis réessayez. Source "
                    "ignorée pour ce run."
                )
                _APEC_DISABLED = True
                return None

            result = page.evaluate(_APEC_BROWSER_JS, payload)
            status = int((result or {}).get("status") or 0)
            text = str((result or {}).get("text") or "")

            if status == 403:
                # Le jeton DataDome a pu tourner : recharge la page et réessaie.
                _APEC_BROWSER_STATE["ready"] = False
                if _apec_browser_prepare_locked(page):
                    result = page.evaluate(_APEC_BROWSER_JS, payload)
                    status = int((result or {}).get("status") or 0)
                    text = str((result or {}).get("text") or "")

            if status != 200:
                if status == 403:
                    logger.warning(
                        "APEC : HTTP 403 via Edge (DataDome). La session "
                        "navigateur a été bloquée. Attendez quelques minutes "
                        "puis relancez ; pour valider un captcha, relancez "
                        "avec APEC_BROWSER_SILENT=0. Si le "
                        "blocage persiste, supprimez le profil "
                        "data/apec_browser_profile (il sera recréé) ou "
                        "utilisez le mode HTTP avec APEC_USE_BROWSER=0 et un "
                        "cookie valide."
                    )
                elif status == 429:
                    logger.warning(
                        "APEC : HTTP 429 via Edge. Trop de requêtes : "
                        "attendez avant de relancer la collecte."
                    )
                else:
                    logger.warning("APEC : HTTP %s via Edge.", status)
                if status in {403, 429}:
                    _APEC_DISABLED = True
                return None

            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("réponse JSON inattendue")
            return data
        except Exception as exc:  # noqa: BLE001 - Playwright/JSON
            logger.warning("APEC : erreur du navigateur (%s).", exc)
            _apec_browser_close_locked()
            return None


def _apec_frame(data: dict[str, Any], search_term: str) -> pd.DataFrame:
    """Convertit la réponse JSON APEC en DataFrame filtré par date."""
    rows = []
    for offre in data.get("resultats") or []:
        row = _apec_row(offre)
        if row is None or not _keep_date(row["date_posted"]):
            continue
        rows.append(row)

    logger.info("APEC : %s offre(s) retenue(s) pour %r", len(rows), search_term)
    return _to_frame(rows)


def _collect_apec(
    search_term: str, results_wanted: int, fetch_descriptions: bool
) -> pd.DataFrame:
    global _APEC_DISABLED
    if _APEC_DISABLED:
        return _empty()

    payload = {
        "motsCles": search_term,
        "typeClient": "CADRE",
        "sorts": [{"type": "DATE", "direction": "DESCENDING"}],
        "pagination": {
            "range": min(max(int(results_wanted), 1), 100),
            "startIndex": 0,
        },
        "activeFiltre": True,
    }
    if _apec_browser_enabled():
        data = _apec_browser_search(payload)
        if data is not None:
            return _apec_frame(data, search_term)
        if _APEC_DISABLED:
            return _empty()
        logger.warning("APEC : mode navigateur indisponible, repli HTTP.")

    cookie, user_agent = _apec_credentials()
    session = _apec_session(cookie, user_agent)
    if cookie:
        # Une visite de la page d'accueil laisse DataDome rafraîchir son cookie
        # (le jeton de session tourne régulièrement).
        try:
            session.get("https://www.apec.fr/", timeout=15)
        except _APEC_HTTP_ERRORS:
            pass

    try:
        response = session.post(config.APEC_API_URL, json=payload, timeout=25)
    except _APEC_HTTP_ERRORS as exc:
        logger.warning("APEC : collecte impossible (%s)", exc)
        return _empty()

    if response.status_code in {403, 429}:
        _APEC_DISABLED = True
        if response.status_code == 403:
            logger.warning(
                "APEC : accès refusé (HTTP 403, protection DataDome). "
                "Source ignorée pour ce run. %s",
                _apec_cookie_hint(bool(cookie)),
            )
        else:
            logger.warning(
                "APEC : trop de requêtes (HTTP 429). Source ignorée pour ce run."
            )
        return _empty()
    if response.status_code != 200:
        logger.warning("APEC : HTTP %s", response.status_code)
        return _empty()

    try:
        data = response.json()
    except ValueError:
        logger.warning("APEC : réponse JSON invalide")
        return _empty()

    return _apec_frame(data, search_term)


# ---------------------------------------------------------------------------
# Jooble — site France via navigateur réel (Cloudflare)
# ---------------------------------------------------------------------------
_JOOBLE_DISABLED = False
_JOOBLE_BROWSER_LOCK = threading.Lock()
_JOOBLE_BROWSER_STATE: dict[str, Any] = {
    "playwright": None,
    "context": None,
    "page": None,
}
_JOOBLE_BROWSER_WARNED = False
_JOOBLE_BROWSER_UNAVAILABLE = False
_JOOBLE_CARD_JS = """
() => {
  const cards = [...document.querySelectorAll('[data-test-name="_jobCard"]')];
  return cards.map((card) => {
    const link = card.querySelector('a.job_card_link');
    const companyElement = card.querySelector('[data-test-name="_companyName"]');
    const company = companyElement ? companyElement.innerText.trim() : '';
    const locationElement = card.querySelector(
      '.gFo59w .caption, a[href*="/emploi/"] .caption'
    );
    const lines = card.innerText
      .split('\\n')
      .map((line) => line.trim())
      .filter(Boolean);
    let location = locationElement ? locationElement.innerText.trim() : '';
    let dateText = '';
    const locationIndex = location ? lines.lastIndexOf(location) : -1;
    if (locationIndex >= 0) {
      dateText = lines[locationIndex + 1] || '';
    } else {
      const companyIndex = company ? lines.lastIndexOf(company) : -1;
      if (companyIndex >= 0) {
        location = lines[companyIndex + 1] || '';
        dateText = lines[companyIndex + 2] || '';
      }
    }
    const salaryElement = card.querySelector('.b97WnG');
    const snippetElement = card.querySelector('.GEyos4');
    return {
      id: card.id || '',
      href: link ? link.href : '',
      title: link ? link.innerText.trim() : '',
      company: company,
      location: location,
      date_text: dateText,
      salary: salaryElement ? salaryElement.innerText.trim() : '',
      snippet: snippetElement ? snippetElement.innerText.trim() : '',
      tags: [...card.querySelectorAll('[data-test-name="_jobTag"]')]
        .map((tag) => tag.innerText.trim())
        .filter(Boolean),
    };
  });
}
"""


def _jooble_url(search_term: str) -> str:
    """URL de recherche Jooble France pour un terme et la ville de référence."""
    base = str(getattr(config, "JOOBLE_BASE_URL", "https://fr.jooble.org")).rstrip(
        "/"
    )
    slug = quote(str(search_term).strip().lower().replace(" ", "-"), safe="")
    city = str(
        getattr(config, "REFERENCE_CITY", "")
        or getattr(config, "LOCATION", "")
        or "France"
    ).strip()
    return f"{base}/emploi-{slug}/{quote(city, safe='')}"


def _parse_jooble_date(card: dict[str, Any]) -> date | None:
    """Date Jooble : jobAge (heures) dans le lien, sinon texte relatif."""
    href = str(card.get("href") or "")
    raw_age = (parse_qs(urlparse(href).query).get("jobAge") or [""])[0]
    try:
        age_hours = float(raw_age)
    except (TypeError, ValueError):
        age_hours = None
    if age_hours is not None and age_hours >= 0:
        return (datetime.now(timezone.utc) - timedelta(hours=age_hours)).date()

    text = normalize_text(card.get("date_text"))
    if "aujourd'hui" in text or "aujourd hui" in text:
        return datetime.now(timezone.utc).date()
    if "hier" in text:
        return (datetime.now(timezone.utc) - timedelta(days=1)).date()
    match = re.search(
        r"il y a\s+(\d+)\s*(minute|min|heure|h|jour|semaine|mois|an)", text
    )
    if not match:
        return None
    amount = int(match.group(1))
    unit = match.group(2)
    if unit in {"minute", "min"}:
        delta = timedelta(minutes=amount)
    elif unit in {"heure", "h"}:
        delta = timedelta(hours=amount)
    elif unit == "jour":
        delta = timedelta(days=amount)
    elif unit == "semaine":
        delta = timedelta(weeks=amount)
    elif unit == "mois":
        delta = timedelta(days=30 * amount)
    else:
        delta = timedelta(days=365 * amount)
    return (datetime.now(timezone.utc) - delta).date()


def _jooble_row(card: dict[str, Any]) -> dict | None:
    """Convertit une carte Jooble en ligne du format commun."""
    title = str(card.get("title") or "").strip()
    href = str(card.get("href") or "").strip()
    if not title or not href:
        return None

    location = str(card.get("location") or "").strip()
    company = str(card.get("company") or "").strip()
    salary = str(card.get("salary") or "").strip()
    tags = " ".join(str(tag) for tag in card.get("tags") or [] if tag)
    description = _clean_text(card.get("snippet"))
    remote, wfh = _remote_from_text(title, location, description, tags)
    job_type = (
        _contract_job_type(tags) or _contract_job_type(title) or "other"
    )
    return {
        "id": str(card.get("id") or href),
        "site": "jooble",
        "job_url": href,
        "job_url_direct": None,
        "title": title,
        "company": company or None,
        "location": location or None,
        "date_posted": _parse_jooble_date(card),
        "job_type": job_type,
        "salary_source": "jooble" if salary else None,
        "interval": None,
        "min_amount": None,
        "max_amount": None,
        "currency": None,
        "is_remote": remote,
        "description": description or None,
        "company_logo": None,
        "company_url": None,
        "work_from_home_type": wfh,
    }



# ---------------------------------------------------------------------------
def _jooble_browser_close_locked() -> None:
    """Ferme le contexte Jooble (appelé avec le verrou)."""
    context = _JOOBLE_BROWSER_STATE.get("context")
    _JOOBLE_BROWSER_STATE.update(playwright=None, context=None, page=None)
    if context is not None:
        try:
            context.close()
        except Exception:  # noqa: BLE001 - fermeture au mieux
            pass


def close_jooble_browser() -> None:
    """Ferme la fenêtre Edge Jooble si elle est ouverte (no-op sinon)."""
    with _JOOBLE_BROWSER_LOCK:
        _jooble_browser_close_locked()


atexit.register(close_jooble_browser)


def _jooble_browser_start_locked() -> Any:
    """Démarre Edge pour Jooble (profil persistant) et renvoie la page."""
    global _JOOBLE_BROWSER_WARNED, _JOOBLE_BROWSER_UNAVAILABLE
    if _JOOBLE_BROWSER_UNAVAILABLE:
        return None
    page = _JOOBLE_BROWSER_STATE.get("page")
    if page is not None:
        try:
            if not page.is_closed():
                return page
        except Exception:  # noqa: BLE001 - page invalide, on recrée
            pass

    _jooble_browser_close_locked()
    try:
        playwright = _shared_playwright()
    except ImportError:
        if not _JOOBLE_BROWSER_WARNED:
            logger.warning(
                "Jooble : mode navigateur indisponible (playwright n'est pas "
                "installé). Installez-le avec « pip install playwright »."
            )
            _JOOBLE_BROWSER_WARNED = True
        _JOOBLE_BROWSER_UNAVAILABLE = True
        return None
    except Exception as exc:  # noqa: BLE001 - instance Playwright indisponible
        logger.warning("Jooble : Playwright indisponible (%s).", exc)
        _JOOBLE_BROWSER_UNAVAILABLE = True
        return None

    profile = Path(
        getattr(
            config,
            "JOOBLE_BROWSER_PROFILE",
            config.DATA_DIR / "jooble_browser_profile",
        )
    )
    context = None
    headless = bool(getattr(config, "JOOBLE_BROWSER_HEADLESS", False))
    silent = _browser_silent_mode("JOOBLE")
    try:
        profile.mkdir(parents=True, exist_ok=True)
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            channel=str(getattr(config, "JOOBLE_BROWSER_CHANNEL", "msedge")),
            headless=headless,
            locale="fr-FR",
            timezone_id="Europe/Paris",
            args=_browser_launch_args(headless, silent),
        )
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', "
            "{get: () => undefined});"
        )
        page = context.pages[0] if context.pages else context.new_page()
        if not headless and silent:
            # Collecte silencieuse : la fenêtre est déplacée hors de l'écran.
            _move_browser_window_offscreen(context, page)
        timeout = max(int(getattr(config, "JOOBLE_BROWSER_TIMEOUT", 60)), 15)
        page.set_default_timeout(timeout * 1000)
        _JOOBLE_BROWSER_STATE.update(
            playwright=playwright, context=context, page=page
        )
        logger.info(
            "Jooble : navigateur Edge prêt (profil %s%s).",
            profile,
            ", fenêtre hors écran" if silent and not headless else "",
        )
        return page
    except Exception as exc:  # noqa: BLE001 - dépend du navigateur installé
        if context is not None:
            try:
                context.close()
            except Exception:  # noqa: BLE001
                pass
        if not _JOOBLE_BROWSER_WARNED:
            logger.warning(
                "Jooble : impossible de démarrer Edge (%s). Vérifiez que "
                "Microsoft Edge est installé.",
                exc,
            )
            _JOOBLE_BROWSER_WARNED = True
        _JOOBLE_BROWSER_UNAVAILABLE = True
        return None


def _jooble_load_cards_locked(
    page: Any, url: str, results_wanted: int
) -> list[dict[str, Any]] | None:
    """Charge la recherche Jooble et renvoie les cartes (None si bloqué)."""
    timeout = max(int(getattr(config, "JOOBLE_BROWSER_TIMEOUT", 60)), 15)
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout * 1000)
    except Exception as exc:  # noqa: BLE001 - navigation interrompue
        logger.warning("Jooble : chargement impossible (%s).", exc)
        return None

    deadline = time.time() + min(timeout, 45)
    cards: list[dict[str, Any]] = []
    while time.time() < deadline:
        try:
            cards = page.evaluate(_JOOBLE_CARD_JS)
        except Exception:  # noqa: BLE001 - page en cours de rendu
            cards = []
        if cards:
            break
        page.wait_for_timeout(1500)

    if not cards:
        try:
            body = page.locator("body").inner_text(timeout=5000)[:3000].lower()
            title = page.title().lower()
        except Exception:  # noqa: BLE001 - page fermée
            body, title = "", ""
        blocked = any(
            marker in f"{title} {body}"
            for marker in (
                "un instant",
                "just a moment",
                "verification de securite",
                "vérification de sécurité",
                "cloudflare",
            )
        )
        if blocked:
            logger.warning(
                "Jooble : Cloudflare bloque Edge. Relancez avec "
                "JOOBLE_BROWSER_SILENT=0 pour afficher la fenêtre, validez la "
                "vérification, puis relancez la collecte. Source ignorée pour "
                "ce run."
            )
            return None
        logger.info("Jooble : aucune carte d'offre trouvée sur la page.")
        return []

    target = min(max(int(results_wanted), 1), 100)
    for _ in range(8):
        if len(cards) >= target:
            break
        before = len(cards)
        try:
            page.evaluate(
                """() => {
                    const scroller = document.querySelector(
                        '.infinite-scroll-component'
                    );
                    if (scroller) {
                        scroller.scrollTop = scroller.scrollHeight;
                    }
                    window.scrollTo(0, document.body.scrollHeight);
                }"""
            )
            page.mouse.wheel(0, 5000)
            page.wait_for_timeout(1800)
            cards = page.evaluate(_JOOBLE_CARD_JS)
        except Exception:  # noqa: BLE001 - page en cours de rendu
            break
        if len(cards) <= before:
            break
    return cards[:target]


def _collect_jooble(
    search_term: str, results_wanted: int, fetch_descriptions: bool
) -> pd.DataFrame:
    """Collecte Jooble France via un vrai Edge (Cloudflare)."""
    global _JOOBLE_DISABLED
    if _JOOBLE_DISABLED:
        return _empty()

    url = _jooble_url(search_term)
    with _JOOBLE_BROWSER_LOCK:
        page = _jooble_browser_start_locked()
        if page is None:
            return _empty()
        try:
            cards = _jooble_load_cards_locked(page, url, results_wanted)
            if cards is None:
                _JOOBLE_DISABLED = True
                return _empty()
            rows = []
            for card in cards:
                row = _jooble_row(card)
                if row is None or not _keep_date(row["date_posted"]):
                    continue
                rows.append(row)
            logger.info(
                "Jooble : %s offre(s) retenue(s) pour %r", len(rows), search_term
            )
            return _to_frame(rows)
        except Exception as exc:  # noqa: BLE001 - navigateur/parsing
            logger.warning("Jooble : erreur du navigateur (%s).", exc)
            _jooble_browser_close_locked()
            return _empty()



# ---------------------------------------------------------------------------
# ArtStation Jobs — API publique JSON
# ---------------------------------------------------------------------------
ARTSTATION_HEADERS = {
    "Accept": "application/json",
    "Referer": config.ARTSTATION_JOBS_REFERER,
}
_ARTSTATION_INTERVAL = {
    "hour": "hourly",
    "hourly": "hourly",
    "day": "daily",
    "daily": "daily",
    "week": "weekly",
    "weekly": "weekly",
    "month": "monthly",
    "monthly": "monthly",
    "year": "yearly",
    "yearly": "yearly",
}


def _artstation_salary(value: object) -> tuple[float | None, float | None, str | None, str | None]:
    """Montants, devise et intervalle d'un salaire ArtStation."""
    if not isinstance(value, dict):
        return None, None, None, None
    minimum = value.get("min_salary")
    maximum = value.get("max_salary")
    currency = str(value.get("currency") or "").strip() or None
    period = str(value.get("period") or "").strip().lower()
    interval = _ARTSTATION_INTERVAL.get(period)
    return minimum, maximum, currency, interval


def _artstation_row(job: dict) -> dict | None:
    """Transforme une offre ArtStation en ligne du schéma commun."""
    title = str(job.get("title") or "").strip()
    hash_id = str(job.get("hash_id") or "").strip()
    if not title or not hash_id:
        return None

    company_data = job.get("recruitment_company") or {}
    company = str(
        job.get("company_name")
        or (company_data.get("name") if isinstance(company_data, dict) else "")
        or ""
    ).strip()

    location_names: list[str] = []
    localities = job.get("recruitment_localities") or []
    if isinstance(localities, list):
        for item in localities:
            local = item.get("locality") if isinstance(item, dict) else None
            if not isinstance(local, dict):
                continue
            name = str(
                local.get("formatted_name")
                or _format_location(
                    local.get("city_name"),
                    local.get("subdivision_1_name"),
                    local.get("country_name"),
                )
                or ""
            ).strip()
            if name:
                location_names.append(name)
    location = ", ".join(dict.fromkeys(location_names)) or None

    remote = bool(job.get("work_remotely"))
    if remote and not location:
        location = "Remote"

    placement = job.get("listing_placement") or {}
    posted_at = (
        placement.get("posted_at")
        if isinstance(placement, dict)
        else None
    ) or job.get("created_at")
    description = _join_nonempty(
        [
            _clean_text(job.get("description")),
            _clean_text(job.get("about")),
            (
                "Compétences : " + str(job.get("skills")).strip()
                if str(job.get("skills") or "").strip()
                else ""
            ),
        ]
    )

    minimum, maximum, currency, interval = _artstation_salary(
        job.get("salary_range")
    )
    logo = company_data.get("logo_thumb_url") if isinstance(company_data, dict) else None
    return {
        "id": f"artstation:{hash_id}",
        "site": "artstation",
        "job_url": f"https://www.artstation.com/jobs/{hash_id}",
        "job_url_direct": job.get("apply_link") or None,
        "title": title,
        "company": company or None,
        "location": location,
        "date_posted": _parse_iso_date(posted_at),
        "job_type": _contract_job_type(job.get("job_type")),
        "salary_source": "artstation" if minimum is not None or maximum is not None else None,
        "interval": interval,
        "min_amount": minimum,
        "max_amount": maximum,
        "currency": currency,
        "is_remote": remote,
        "description": description or None,
        "company_logo": logo or None,
        "company_url": str(job.get("company_url") or "").strip() or None,
        "work_from_home_type": "Remote" if remote else None,
    }


def _collect_artstation(
    search_term: str, results_wanted: int, fetch_descriptions: bool
) -> pd.DataFrame:
    """Collecte ArtStation Jobs, page par page, avec la recherche du site."""
    wanted = max(int(results_wanted), 1)
    per_page = 30
    pages = min(10, max(1, (wanted + per_page - 1) // per_page))
    rows: list[dict] = []
    total_count = 0

    for page in range(1, pages + 1):
        params: dict[str, object] = {"page": page, "per_page": per_page}
        if search_term.strip():
            params["query"] = search_term.strip()
        try:
            response = _request(
                config.ARTSTATION_JOBS_URL,
                params=params,
                headers=ARTSTATION_HEADERS,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            logger.warning("ArtStation : collecte impossible (%s).", exc)
            break

        jobs = payload.get("data") or []
        total_count = int(payload.get("total_count") or 0)
        if not isinstance(jobs, list) or not jobs:
            break

        for job in jobs:
            if not isinstance(job, dict):
                continue
            row = _artstation_row(job)
            if row is None or not _keep_date(row["date_posted"]):
                continue
            rows.append(row)
            if len(rows) >= wanted:
                break

        if len(rows) >= wanted or len(jobs) < per_page:
            break
        if total_count and page * per_page >= total_count:
            break

    logger.info(
        "ArtStation : %s offre(s) retenue(s) pour %r (%s disponible(s)).",
        len(rows),
        search_term,
        total_count or "?",
    )
    return _to_frame(rows[:wanted])


# ---------------------------------------------------------------------------
# France Travail — API Offres d'emploi v2 (OAuth2)
# ---------------------------------------------------------------------------
_FT_TOKEN_LOCK = threading.Lock()
_FT_TOKEN: tuple[str, float] | None = None


def _france_travail_token() -> str:
    """Jeton OAuth2 France Travail, mis en cache jusqu'à expiration."""
    global _FT_TOKEN
    client_id = str(config.FRANCE_TRAVAIL_CLIENT_ID or "").strip()
    client_secret = str(config.FRANCE_TRAVAIL_CLIENT_SECRET or "").strip()
    if not client_id or not client_secret:
        logger.warning(
            "France Travail : renseignez le Client ID et le Client Secret "
            "dans la carte Recherche de l'interface."
        )
        return ""

    with _FT_TOKEN_LOCK:
        now = time.time()
        if _FT_TOKEN and _FT_TOKEN[1] > now + 30:
            return _FT_TOKEN[0]
        try:
            response = requests.post(
                config.FRANCE_TRAVAIL_TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "scope": config.FRANCE_TRAVAIL_SCOPE,
                },
                timeout=20,
            )
        except requests.RequestException as exc:
            logger.warning("France Travail : jeton indisponible (%s).", exc)
            return ""

        if response.status_code != 200:
            logger.warning(
                "France Travail : authentification refusée (HTTP %s).",
                response.status_code,
            )
            return ""
        try:
            payload = response.json()
            token = str(payload.get("access_token") or "").strip()
            expires_in = int(payload.get("expires_in") or 0)
        except (ValueError, TypeError, AttributeError):
            logger.warning("France Travail : réponse d'authentification invalide.")
            return ""
        if not token:
            logger.warning("France Travail : jeton absent de la réponse.")
            return ""
        _FT_TOKEN = (token, now + max(expires_in, 60))
        return token


def _france_travail_salary(value: object) -> tuple[str | None, str | None]:
    """Texte et intervalle du salaire France Travail."""
    if not isinstance(value, dict):
        return None, None
    text = str(value.get("libelle") or value.get("commentaire") or "").strip()
    if not text:
        return None, None
    normalized = normalize_text(text)
    interval = None
    for marker, label in (
        ("annuel", "yearly"),
        ("annual", "yearly"),
        ("mensuel", "monthly"),
        ("monthly", "monthly"),
        ("horaire", "hourly"),
        ("hourly", "hourly"),
        ("journalier", "daily"),
        ("daily", "daily"),
    ):
        if marker in normalized:
            interval = label
            break
    return text, interval


def _france_travail_row(offer: dict) -> dict | None:
    """Transforme une offre France Travail en ligne du schéma commun."""
    title = str(offer.get("intitule") or "").strip()
    offer_id = str(offer.get("id") or "").strip()
    if not title or not offer_id:
        return None

    lieu = offer.get("lieuTravail") or {}
    location = ""
    if isinstance(lieu, dict):
        location = str(
            lieu.get("libelle")
            or _format_location(
                lieu.get("commune"),
                lieu.get("codePostal"),
                lieu.get("pays"),
            )
            or ""
        ).strip()
    entreprise = offer.get("entreprise") or {}
    company = str(
        entreprise.get("nom") if isinstance(entreprise, dict) else ""
    ).strip()
    contrat = str(
        offer.get("typeContratLibelle") or offer.get("typeContrat") or ""
    ).strip()
    description = _clean_text(offer.get("description"))
    competences = offer.get("competences") or []
    if isinstance(competences, list):
        lines = [
            str(item.get("libelle") or "").strip()
            for item in competences
            if isinstance(item, dict) and str(item.get("libelle") or "").strip()
        ]
        if lines:
            description = _join_nonempty(
                [description, "Compétences : " + ", ".join(lines)]
            )
    salary_text, interval = _france_travail_salary(offer.get("salaire"))
    if salary_text:
        description = _join_nonempty([description, "Salaire : " + salary_text])

    origine = offer.get("origineOffre") or {}
    url = str(origine.get("urlOrigine") if isinstance(origine, dict) else "").strip()
    if not url:
        url = (
            "https://candidat.francetravail.fr/offres/recherche/detail/"
            + quote(offer_id, safe="")
        )

    remote, wfh = _remote_from_text(location, description)

    return {
        "id": f"francetravail:{offer_id}",
        "site": "francetravail",
        "job_url": url,
        "job_url_direct": None,
        "title": title,
        "company": company or None,
        "location": location or None,
        "date_posted": _parse_iso_date(
            offer.get("dateCreation") or offer.get("dateActualisation")
        ),
        "job_type": _contract_job_type(contrat),
        "salary_source": "francetravail" if salary_text else None,
        "interval": interval,
        "min_amount": None,
        "max_amount": None,
        "currency": "EUR" if salary_text else None,
        "is_remote": remote,
        "description": description or None,
        "company_logo": (
            str(entreprise.get("logo") or "").strip() or None
            if isinstance(entreprise, dict)
            else None
        ),
        "company_url": None,
        "work_from_home_type": wfh,
    }


def _collect_france_travail(
    search_term: str, results_wanted: int, fetch_descriptions: bool
) -> pd.DataFrame:
    """Collecte France Travail pour un terme de recherche."""
    token = _france_travail_token()
    if not token:
        return _empty()

    limit = max(1, min(int(results_wanted), 150))
    params = {
        "motsCles": search_term.strip(),
        "range": f"0-{limit - 1}",
        "sort": "1",
    }
    headers = {
        **HEADERS,
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }
    try:
        response = requests.get(
            config.FRANCE_TRAVAIL_API_URL,
            params=params,
            headers=headers,
            timeout=30,
        )
        if response.status_code == 204:
            return _empty()
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("France Travail : collecte impossible (%s).", exc)
        return _empty()

    offers = payload.get("resultats") if isinstance(payload, dict) else None
    if not isinstance(offers, list):
        return _empty()

    rows = []
    for offer in offers:
        if not isinstance(offer, dict):
            continue
        row = _france_travail_row(offer)
        if row is None or not _keep_date(row["date_posted"]):
            continue
        rows.append(row)
    logger.info(
        "France Travail : %s offre(s) retenue(s) pour %r",
        len(rows),
        search_term,
    )
    return _to_frame(rows[:limit])


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------
def collect(
    site: str, search_term: str, results_wanted: int, fetch_descriptions: bool
) -> pd.DataFrame:
    """Collecte une source personnalisée. Renvoie un DataFrame vide si échec."""
    if site == "wttj":
        return _collect_wttj(search_term, results_wanted, fetch_descriptions)
    if site == "afjv":
        return _collect_afjv(search_term, results_wanted, fetch_descriptions)
    if site == "profilculture":
        return _collect_profilculture(
            search_term, results_wanted, fetch_descriptions
        )
    if site == "apec":
        return _collect_apec(search_term, results_wanted, fetch_descriptions)
    if site == "jooble":
        return _collect_jooble(search_term, results_wanted, fetch_descriptions)
    if site == "francetravail":
        return _collect_france_travail(
            search_term, results_wanted, fetch_descriptions
        )
    if site == "artstation":
        return _collect_artstation(search_term, results_wanted, fetch_descriptions)
    logger.error("Source personnalisée inconnue : %r", site)
    return _empty()


def _collect_profilculture(
    search_term: str, results_wanted: int, fetch_descriptions: bool
) -> pd.DataFrame:
    cards = [
        card
        for card in _pc_recent_cards()
        if _matches_search_term(
            f"{card['title']} {card['location']}", search_term
        )
    ]
    rows = []
    for card in cards[: max(int(results_wanted), 1)]:
        rows.append(_pc_row(card, fetch_descriptions))
    logger.info(
        "Profil Culture : %s offre(s) correspondant à %r",
        len(rows),
        search_term,
    )
    return _to_frame(rows)


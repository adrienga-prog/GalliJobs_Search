"""analyze_linkedin_429.py — analyse des 429 LinkedIn (tentatives et temps).

Le script croise trois sources :

- ``data/linkedin_probe.jsonl`` : sonde de collecte (une ligne par recherche
  LinkedIn, avec le nombre de requêtes HTTP, le rang du premier 429 et les
  délais) ;
- ``logs/aggregator.log*``, ``logs/collecte_*.log``, ``logs/webapp_run.log`` :
  requêtes LinkedIn et blocages (même sans sonde) ;
- ``logs/debug.log*`` : détail HTTP (pages ``start=0``, ``start=10``…), utilisé
  pour compter les tentatives quand la sonde n'existe pas encore.

Exemples :
    python analyze_linkedin_429.py
    python analyze_linkedin_429.py --days 7 --profile exemple --verbose
    python analyze_linkedin_429.py --csv data/linkedin_429.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean, median
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

import config  # noqa: E402

TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
LINE_TS_RE = re.compile(r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")
PROFILE_RE = re.compile(r"=== Début du profil (?P<profile>\S+) ===")
QUERY_RE = re.compile(
    r"\|\s*collector\s*\|\s*Collecte \| site=linkedin \| "
    r"recherche='(?P<term>.*?)' \| demandées=(?P<wanted>\d+)"
)
END_RE = re.compile(
    r"\|\s*collector\s*\|\s*Collecte terminée \| site=linkedin \| "
    r"'(?P<term>.*?)' \| (?P<offers>\d+) offre\(s\) en (?P<duration>[\d.]+) s"
)
HTTP_RE = re.compile(
    r'"GET (?P<path>[^"]*seeMoreJobPostings/search[^"]*) HTTP/1\.[01]" '
    r"(?P<status>\d{3})"
)
BLOCKED_RE = re.compile(
    r"\b(?:429|999)\b|requêtes limitées|Erreurs JobSpy \| site=linkedin",
    re.IGNORECASE,
)
BLOCKED_STATUSES = {429, 999}
LOG_GLOBS = (
    "aggregator.log*",
    "collecte_*.log",
    "webapp_run.log",
    "debug.log*",
)


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, TIME_FORMAT)
    except ValueError:
        return None


def iter_log_files() -> list[Path]:
    """Journaux présents dans ``logs/`` (rotation incluse), sans doublon."""
    files: list[Path] = []
    for pattern in LOG_GLOBS:
        files.extend(sorted(config.LOG_DIR.glob(pattern)))
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in files:
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        unique.append(path)
    return unique


def parse_logs(paths: Iterable[Path]) -> list[dict[str, Any]]:
    """Extrait les recherches LinkedIn (et leur blocage) des journaux."""
    records: list[dict[str, Any]] = []
    for path in paths:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        profile = "inconnu"
        run_started: datetime | None = None
        run_key = 0
        query_index = 0
        previous_end: datetime | None = None
        current: dict[str, Any] | None = None

        def flush() -> None:
            nonlocal current
            if current is not None:
                records.append(finalize_log_record(current))
                current = None

        for line in lines:
            ts_match = LINE_TS_RE.match(line)
            timestamp = _parse_ts(ts_match.group("ts") if ts_match else None)

            profile_match = PROFILE_RE.search(line)
            if profile_match:
                flush()
                profile = profile_match.group("profile")
                run_started = timestamp
                run_key += 1
                query_index = 0
                previous_end = None
                continue

            query_match = QUERY_RE.search(line)
            if query_match:
                flush()
                query_index += 1
                current = {
                    "file": path.name,
                    "profile": profile,
                    "run_id": f"{path.name}:{run_key}:{profile}",
                    "query_index": query_index,
                    "search_term": query_match.group("term"),
                    "wanted": int(query_match.group("wanted")),
                    "started_dt": timestamp,
                    "ended_dt": None,
                    "duration_s": None,
                    "offers": None,
                    "blocked": False,
                    "http": [],
                    "run_started_dt": run_started,
                    "previous_end_dt": previous_end,
                }
                continue

            if current is None:
                continue

            http_match = HTTP_RE.search(line)
            if http_match:
                current["http"].append(
                    (timestamp, int(http_match.group("status")))
                )
            if BLOCKED_RE.search(line):
                current["blocked"] = True
            end_match = END_RE.search(line)
            if end_match:
                current["ended_dt"] = timestamp
                current["duration_s"] = float(end_match.group("duration"))
                current["offers"] = int(end_match.group("offers"))
                previous_end = timestamp
                flush()
        flush()
    return records


def finalize_log_record(raw: dict[str, Any]) -> dict[str, Any]:
    """Complète une mesure issue des journaux (rangs, délais, statuts)."""
    http = list(raw["http"])
    statuses = [status for _, status in http]
    first_blocked = next(
        (
            index
            for index, status in enumerate(statuses, start=1)
            if status in BLOCKED_STATUSES
        ),
        None,
    )
    started = raw["started_dt"]
    ended = raw["ended_dt"]
    previous_end = raw["previous_end_dt"]
    run_started = raw["run_started_dt"]
    intervals = [
        round((later[0] - earlier[0]).total_seconds(), 2)
        for earlier, later in zip(http, http[1:], strict=False)
        if earlier[0] is not None and later[0] is not None
    ]
    return {
        "source": "log",
        "file": raw["file"],
        "profile": raw["profile"],
        "run_id": raw["run_id"],
        "query_index": raw["query_index"],
        "search_term": raw["search_term"],
        "started_at": started,
        "ended_at": ended,
        "duration_s": raw["duration_s"],
        "offers": raw["offers"],
        "blocked": bool(raw["blocked"]) or first_blocked is not None,
        "http_statuses": statuses,
        "first_429_attempt": first_blocked,
        "inter_http_s": intervals,
        "since_previous_query_s": (
            round((started - previous_end).total_seconds(), 2)
            if started is not None and previous_end is not None
            else None
        ),
        "since_run_start_s": (
            round((started - run_started).total_seconds(), 2)
            if started is not None and run_started is not None
            else None
        ),
        "http_known": bool(statuses),
    }


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    # Heure locale sans fuseau : les journaux sont naïfs, on reste homogène.
    return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo else parsed


def _number(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def load_probe(path: Path | None = None) -> list[dict[str, Any]]:
    """Charge la sonde ``linkedin_probe.jsonl`` (liste vide si absente)."""
    probe_path = path or (BASE_DIR / "data" / "linkedin_probe.jsonl")
    try:
        lines = probe_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    records: list[dict[str, Any]] = []
    for line in lines:
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        started = _parse_iso(data.get("started_at")) or _parse_iso(
            data.get("timestamp")
        )
        if started is None:
            continue
        statuses = [
            int(status)
            for status in data.get("http_statuses") or []
            if isinstance(status, (int, float)) or str(status).isdigit()
        ]
        attempts = data.get("first_429_attempt")
        records.append(
            {
                "source": "probe",
                "file": probe_path.name,
                "profile": str(data.get("profile") or "inconnu"),
                "run_id": str(data.get("run_id") or ""),
                "query_index": int(_number(data.get("query_index")) or 0),
                "search_term": str(data.get("search_term") or ""),
                "started_at": started,
                "ended_at": _parse_iso(data.get("ended_at")),
                "duration_s": _number(data.get("duration_s")),
                "offers": int(_number(data.get("offers")) or 0),
                "blocked": bool(data.get("blocked")),
                "http_statuses": statuses,
                "first_429_attempt": (
                    int(attempts) if isinstance(attempts, (int, float)) else None
                ),
                "inter_http_s": [
                    float(value)
                    for value in data.get("inter_http_s") or []
                    if _number(value) is not None
                ],
                "since_previous_query_s": _number(
                    data.get("since_previous_query_s")
                ),
                "since_run_start_s": _number(data.get("since_run_start_s")),
                "http_known": bool(statuses),
            }
        )
    return records


def merge_records(groups: Iterable[Iterable[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Fusionne les sources et supprime les doublons (même profil/heure/terme)."""
    merged: dict[tuple[str, int, str], dict[str, Any]] = {}
    for group in groups:
        for record in group:
            started = record.get("started_at")
            if started is None:
                continue
            key = (
                str(record.get("profile") or ""),
                int(started.timestamp()),
                str(record.get("search_term") or ""),
            )
            existing = merged.get(key)
            if existing is None:
                merged[key] = dict(record)
                continue
            if existing.get("source") != "probe" and record.get("source") == "probe":
                base, other = dict(record), existing
            else:
                base, other = existing, record
            if not base.get("http_statuses") and other.get("http_statuses"):
                base["http_statuses"] = other["http_statuses"]
                base["first_429_attempt"] = other.get("first_429_attempt")
                base["inter_http_s"] = other.get("inter_http_s") or []
                base["http_known"] = True
            for field in ("offers", "duration_s", "since_previous_query_s",
                          "since_run_start_s", "query_index"):
                if base.get(field) in (None, 0) and other.get(field) not in (None, 0):
                    base[field] = other.get(field)
            base["blocked"] = bool(base.get("blocked") or other.get("blocked"))
            merged[key] = base
    return sorted(merged.values(), key=lambda item: item["started_at"])


def filter_records(
    records: list[dict[str, Any]],
    days: int | None = None,
    profile: str | None = None,
) -> list[dict[str, Any]]:
    """Restreint la période (derniers N jours) et éventuellement au profil."""
    filtered = records
    if profile:
        wanted = profile.strip().lower()
        filtered = [
            item for item in filtered if item["profile"].lower() == wanted
        ]
    if days and filtered:
        newest = max(item["started_at"] for item in filtered)
        threshold = newest - timedelta(days=days)
        filtered = [item for item in filtered if item["started_at"] >= threshold]
    return filtered


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Calcule les statistiques de tentatives et les données temporelles."""
    total = len(records)
    blocked = [record for record in records if record.get("blocked")]
    attempts = [
        int(record["first_429_attempt"])
        for record in blocked
        if record.get("first_429_attempt")
    ]
    query_gaps = [
        float(record["since_previous_query_s"])
        for record in records
        if record.get("since_previous_query_s") is not None
    ]
    http_gaps = [
        float(gap)
        for record in records
        for gap in (record.get("inter_http_s") or [])
    ]
    durations = [
        float(record["duration_s"])
        for record in records
        if record.get("duration_s") is not None
    ]
    hours = Counter(record["started_at"].hour for record in blocked)

    runs: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        runs[(record["profile"], record["run_id"])].append(record)

    first_query_rank: Counter = Counter()
    successes_before: list[int] = []
    run_to_first_429: list[float] = []
    for items in runs.values():
        items.sort(key=lambda item: item["started_at"])
        blocked_items = [item for item in items if item.get("blocked")]
        if not blocked_items:
            continue
        first = blocked_items[0]
        first_query_rank[int(first.get("query_index") or 0)] += 1
        successes_before.append(
            sum(
                1
                for item in items
                if item["started_at"] < first["started_at"]
                and not item.get("blocked")
            )
        )
        if first.get("since_run_start_s") is not None:
            run_to_first_429.append(float(first["since_run_start_s"]))

    by_day: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        by_day[record["started_at"].date().isoformat()].append(record)

    return {
        "total": total,
        "blocked": len(blocked),
        "rate": (len(blocked) / total * 100) if total else 0.0,
        "profiles": {record["profile"] for record in records},
        "runs": len(runs),
        "blocked_runs": len(successes_before),
        "attempts": Counter(attempts),
        "attempt_values": attempts,
        "first_query_rank": first_query_rank,
        "query_gaps": query_gaps,
        "http_gaps": http_gaps,
        "durations": durations,
        "hours": hours,
        "successes_before": successes_before,
        "run_to_first_429": run_to_first_429,
        "by_day": by_day,
    }


def _describe(values: list[float], unit: str = " s", digits: int = 1) -> str:
    if not values:
        return "—"
    return (
        f"médiane {median(values):.{digits}f}{unit} · moyenne "
        f"{mean(values):.{digits}f}{unit} · min {min(values):.{digits}f} · "
        f"max {max(values):.{digits}f} · n={len(values)}"
    )


def _counter_lines(counter: Counter, template: str) -> list[str]:
    if not counter:
        return ["  —"]
    return [
        f"  {template.format(value=key)} : {count}"
        for key, count in sorted(counter.items())
    ]


def format_report(
    records: list[dict[str, Any]],
    stats: dict[str, Any],
    verbose: bool = False,
) -> str:
    """Construit le rapport lisible (texte)."""
    lines: list[str] = []
    first = records[0]["started_at"]
    last = records[-1]["started_at"]
    lines.append("=== 429 LinkedIn — analyse ===")
    lines.append(f"Période      : {first:%d/%m/%Y %H:%M:%S} → {last:%d/%m/%Y %H:%M:%S}")
    lines.append(
        f"Recherches   : {stats['total']} · bloquées : {stats['blocked']} "
        f"({stats['rate']:.1f} %) · runs : {stats['runs']} "
        f"(dont {stats['blocked_runs']} bloqué(s))"
    )
    lines.append(f"Profils      : {', '.join(sorted(stats['profiles'])) or '—'}")
    lines.append("")

    lines.append("-- Au bout de combien de tentatives ? --")
    if stats["attempt_values"]:
        lines.append("Premier 429 dans la recherche (rang de la requête HTTP) :")
        lines.extend(_counter_lines(stats["attempts"], "GET n°{value}"))
        lines.append(
            "  → "
            + _describe([float(v) for v in stats["attempt_values"]], " GET", 1)
        )
    else:
        lines.append(
            "Rang HTTP indisponible (aucun journal debug ni mesure de la sonde)."
        )
    lines.append("Premier 429 : rang de la recherche LinkedIn dans le run :")
    lines.extend(_counter_lines(stats["first_query_rank"], "{value}e recherche"))
    lines.append(
        "Recherches réussies avant le premier 429 d'un run : "
        + _describe([float(v) for v in stats["successes_before"]], "", 1)
    )
    lines.append("")

    lines.append("-- Données temporelles --")
    lines.append(
        "Intervalle entre deux recherches LinkedIn : "
        + _describe(stats["query_gaps"])
    )
    lines.append(
        "Intervalle entre deux pages HTTP          : "
        + _describe(stats["http_gaps"])
    )
    lines.append("Durée d'une recherche                     : " + _describe(stats["durations"]))
    lines.append(
        "Début du run → premier 429               : "
        + _describe(stats["run_to_first_429"])
    )
    if stats["hours"]:
        lines.append("Heures des 429 :")
        for hour in range(24):
            count = stats["hours"].get(hour, 0)
            if count:
                lines.append(f"  {hour:02d}h : {count:3d} {'#' * min(40, count)}")
    else:
        lines.append("Heures des 429 : —")
    lines.append("")

    lines.append("-- Par jour --")
    lines.append("  date        recherches  429     %   GET médian du 1er 429")
    for day, items in sorted(stats["by_day"].items()):
        day_blocked = [item for item in items if item.get("blocked")]
        day_attempts = [
            int(item["first_429_attempt"])
            for item in day_blocked
            if item.get("first_429_attempt")
        ]
        median_attempt = f"n°{median(day_attempts):.0f}" if day_attempts else "—"
        rate = (len(day_blocked) / len(items) * 100) if items else 0
        lines.append(
            f"  {day}  {len(items):>10}  {len(day_blocked):>3}  {rate:>5.1f}  "
            f"{median_attempt:>6}"
        )

    if verbose:
        lines.append("")
        lines.append("-- Détail par run --")
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for record in records:
            grouped[(record["profile"], record["run_id"])].append(record)
        ordered = sorted(
            grouped.items(), key=lambda pair: min(i["started_at"] for i in pair[1])
        )
        for (profile, _run_id), items in ordered:
            items.sort(key=lambda item: item["started_at"])
            blocked_items = [item for item in items if item.get("blocked")]
            label = (
                f"{profile} ({items[0]['started_at']:%d/%m %H:%M:%S}, "
                f"{len(items)} recherche(s))"
            )
            if not blocked_items:
                lines.append(f"  {label} : aucun 429")
                continue
            first_block = blocked_items[0]
            attempt = first_block.get("first_429_attempt")
            suffix = f" (GET n°{attempt})" if attempt else ""
            lines.append(
                f"  {label} : 1er 429 sur la recherche "
                f"#{first_block.get('query_index')} "
                f"« {first_block.get('search_term')} »{suffix}, "
                f"{len(blocked_items)} bloquée(s), "
                f"offres avant blocage : {first_block.get('offers') or 0}"
            )
    return "\n".join(lines)


CSV_HEADER = [
    "demarree_le",
    "profil",
    "run",
    "rang_recherche",
    "terme",
    "bloquee",
    "premier_429_get",
    "requetes_http",
    "offres",
    "duree_s",
    "intervalle_recherche_s",
    "depuis_debut_run_s",
]


def write_csv(records: list[dict[str, Any]], path: Path) -> None:
    """Exporte les mesures (séparateur « ; », lisible dans Excel)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(CSV_HEADER)
        for record in records:
            writer.writerow(
                [
                    record["started_at"].strftime("%d/%m/%Y %H:%M:%S"),
                    record["profile"],
                    record["run_id"],
                    record["query_index"],
                    record["search_term"],
                    "oui" if record.get("blocked") else "non",
                    record.get("first_429_attempt") or "",
                    len(record.get("http_statuses") or []),
                    record.get("offers") if record.get("offers") is not None else "",
                    record.get("duration_s") if record.get("duration_s") is not None else "",
                    (
                        record.get("since_previous_query_s")
                        if record.get("since_previous_query_s") is not None
                        else ""
                    ),
                    (
                        record.get("since_run_start_s")
                        if record.get("since_run_start_s") is not None
                        else ""
                    ),
                ]
            )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Analyse des limitations LinkedIn (429) : tentatives HTTP, rangs "
            "et délais, à partir de la sonde et des journaux."
        )
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="Ne garder que les N derniers jours (défaut : tout l'historique).",
    )
    parser.add_argument(
        "--profile",
        default=None,
        help="Restreindre à un profil (ex. exemple).",
    )
    parser.add_argument(
        "--probe",
        default=None,
        help="Chemin de data/linkedin_probe.jsonl (défaut : data/).",
    )
    parser.add_argument(
        "--csv",
        default=None,
        help="Écrit les mesures détaillées dans ce fichier CSV.",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Ajoute le détail par run (premier 429, terme, offres).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    # « reconfigure » n'est exposé que par les flux texte (io.TextIOWrapper) :
    # on récupère la méthode dynamiquement pour rester compatibles et éviter
    # l'erreur de typage sur sys.stdout (TextIO).
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass

    args = build_parser().parse_args(argv)
    probe_path = Path(args.probe) if args.probe else None
    records = merge_records(
        [load_probe(probe_path), parse_logs(iter_log_files())]
    )
    records = filter_records(records, days=args.days, profile=args.profile)
    if not records:
        print(
            "Aucune recherche LinkedIn trouvée : la sonde est absente et les "
            "journaux ne contiennent pas de collecte LinkedIn."
        )
        return 1

    stats = summarize(records)
    print(format_report(records, stats, verbose=args.verbose))
    if args.csv:
        destination = Path(args.csv)
        write_csv(records, destination)
        print(f"\nCSV écrit : {destination.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())




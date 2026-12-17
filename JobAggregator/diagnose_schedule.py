"""diagnose_schedule.py — le planificateur accumule-t-il les collectes ?

Répond à trois questions :

1. les tâches peuvent-elles se lancer **plusieurs fois en même temps** ?
   (politique ``MultipleInstancesPolicy`` et rattrapage ``StartWhenAvailable``) ;
2. y a-t-il des **exécutions manquées** (PC éteint, veille, batterie) ?
3. combien de processus ``main.py`` tournent réellement, et lequel tient le
   verrou de collecte (`data/collecte.lock`) ?

Usage :
    python diagnose_schedule.py
    python diagnose_schedule.py --hours 24
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

import config  # noqa: E402
import run_state  # noqa: E402
import scheduling  # noqa: E402

TIME_RE = re.compile(r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")

_PROCESS_SCRIPT = (
    "$ErrorActionPreference = 'SilentlyContinue'; "
    "$items = @(); "
    "foreach ($p in @(Get-CimInstance Win32_Process -Filter "
    "\"Name='python.exe' OR Name='pythonw.exe'\")) { "
    "if ($p.CommandLine -and $p.CommandLine -match 'main\\.py') { "
    "$items += [pscustomobject]@{ pid = $p.ProcessId; "
    "started = $p.CreationDate.ToString('yyyy-MM-ddTHH:mm:ss'); "
    "cmd = $p.CommandLine } } }; "
    "ConvertTo-Json -InputObject @($items) -Compress -Depth 3"
)


def running_collections() -> list[dict]:
    """Processus ``main.py`` en cours (Windows) : pid, démarrage, commande."""
    if os.name != "nt":
        return []
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                _PROCESS_SCRIPT,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=scheduling.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    try:
        data = json.loads((result.stdout or "").strip() or "[]")
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        data = [data]
    processes = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        processes.append(
            {
                "pid": int(item.get("pid") or 0),
                "started": str(item.get("started") or ""),
                "cmd": str(item.get("cmd") or ""),
            }
        )
    return processes


def recent_runs(hours: int = 6, limit: int = 12) -> list[str]:
    """Derniers démarrages de profil lus dans logs/aggregator.log."""
    since = datetime.now() - timedelta(hours=hours)
    path = config.LOG_DIR / "aggregator.log"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    runs: list[str] = []
    for line in lines:
        if "=== Début du profil" not in line:
            continue
        match = TIME_RE.match(line)
        if not match:
            continue
        try:
            timestamp = datetime.strptime(match.group("ts"), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if timestamp < since:
            continue
        runs.append(line.strip())
    return runs[-limit:]


def format_report(
    status: dict,
    holder: dict | None,
    processes: list[dict],
    runs: list[str],
) -> str:
    """Construit le rapport lisible et son verdict."""
    lines: list[str] = ["=== Diagnostic planification ==="]

    if not status.get("checked"):
        lines.append("Planificateur Windows indisponible : diagnostic des tâches ignoré.")
    elif not status.get("applied"):
        lines.append("Aucune tâche planifiée « GalliJobs Search - … ».")
    else:
        lines.append("Tâches Windows :")
        for task in status.get("tasks") or []:
            lines.append(
                f"  {task.get('name')} | état {task.get('state') or '?'} | "
                f"dernier {task.get('last_run') or '—'} | "
                f"prochain {task.get('next_run') or '—'} | "
                f"toutes les {task.get('interval_hours') or '?'} h | "
                f"manquées {task.get('missed_runs') or 0} | "
                f"instances {task.get('multiple_instances') or '?'}"
            )
        tasks = status.get("tasks") or []
        lines.append(
            "  Réglages : rattrapage des exécutions manquées = "
            f"{'oui' if any(t.get('start_when_available') for t in tasks) else 'non'} ; "
            "démarrage sur batterie = "
            f"{'non' if any(t.get('disallow_on_battery') for t in tasks) else 'oui'}"
        )
    lines.append("")

    if holder:
        lines.append(
            "Verrou de collecte : pris par "
            f"« {holder.get('profile')} » (PID {holder.get('pid')}, "
            f"depuis {holder.get('started_display') or '?'})."
        )
    else:
        lines.append("Verrou de collecte : libre (aucune collecte en cours).")

    lines.append(f"Processus main.py en cours : {len(processes)}")
    for process in processes:
        state = "actif" if holder and process["pid"] == holder.get("pid") else "en attente"
        lines.append(
            f"  PID {process['pid']} ({state}) depuis {process['started'] or '?'}"
        )

    if runs:
        lines.append("")
        lines.append("Derniers démarrages de profil :")
        for line in runs:
            lines.append(f"  {line}")

    lines.append("")
    problems: list[str] = []
    tasks = status.get("tasks") or []
    if any(
        str(task.get("multiple_instances") or "") not in {"", "IgnoreNew"}
        for task in tasks
    ):
        problems.append(
            "une tâche peut ouvrir plusieurs instances simultanées "
            "(MultipleInstancesPolicy)"
        )
    if any(task.get("start_when_available") for task in tasks):
        problems.append(
            "le rattrapage des exécutions manquées est activé "
            "(StartWhenAvailable)"
        )
    missed = sum(int(task.get("missed_runs") or 0) for task in tasks)
    if missed:
        problems.append(f"{missed} déclenchement(s) manqué(s)")
    if len(processes) > 1:
        problems.append(
            f"{len(processes)} processus main.py vivants : "
            "un seul doit être actif, les autres attendent le verrou"
        )

    if problems:
        lines.append("Verdict : ⚠️ " + " ; ".join(problems) + ".")
    else:
        lines.append(
            "Verdict : ✅ pas d'accumulation — une seule collecte à la fois, "
            "aucune exécution manquée, aucun processus en double."
        )
    return "\n".join(lines)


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

    parser = argparse.ArgumentParser(
        description="Vérifie que le planificateur n'accumule pas les collectes."
    )
    parser.add_argument(
        "--hours",
        type=int,
        default=6,
        help="Fenêtre d'observation des derniers démarrages (défaut : 6 h).",
    )
    args = parser.parse_args(argv)

    status = scheduling.tasks_status(force=True)
    holder = run_state.lock_holder()
    processes = running_collections()
    runs = recent_runs(hours=max(1, args.hours))
    print(format_report(status, holder, processes, runs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


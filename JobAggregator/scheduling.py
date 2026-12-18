"""scheduling.py — planification Windows, une tâche par profil.

Chaque profil possède sa propre fréquence, stockée dans la section
"schedule" de son data/profiles/<profil>/settings.json. Aucune heure de
départ n'est stockée : Planifier_collecte.ps1 démarre le profil ~1 minute
après « Appliquer la fréquence » ; si plusieurs profils sont programmés
ensemble, ils sont décalés de 10 minutes les uns des autres pour ne pas
solliciter les mêmes sites en même temps. Les tâches se répètent ensuite
24 h/24.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import config
import profiles

DEFAULT_INTERVAL_HOURS = 2
BASE_DIR = Path(__file__).resolve().parent
TASK_PREFIX = "GalliJobs Search - "
IS_WINDOWS = sys.platform.startswith("win")

# L'interface tourne souvent sans console (pythonw, icône de la zone de
# notification) : sans ce drapeau, chaque powershell.exe lancerait une fenêtre
# visible le temps de la requête. Le drapeau n'existe que sous Windows (0
# ailleurs, valeur neutre pour subprocess).
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# L'état réel des tâches est lu via PowerShell (~0,5 s) : cache court pour ne
# pas relancer un processus à chaque affichage de l'interface.
TASKS_CACHE_SECONDS = 20.0
_tasks_cache: dict | None = None
_tasks_cache_at = 0.0

# ConvertTo-Json renvoie [] pour un tableau vide et un objet seul pour une
# tâche ; les deux cas sont normalisés côté Python. Les réglages de la tâche
# (relances simultanées, rattrapage des exécutions manquées, batterie) sont
# exposés pour que l'interface puisse signaler une éventuelle accumulation.
_TASKS_SCRIPT = (
    "$ErrorActionPreference = 'SilentlyContinue'; "
    "$items = @(); "
    f"foreach ($task in @(Get-ScheduledTask -TaskName '{TASK_PREFIX}*')) {{ "
    "$info = Get-ScheduledTaskInfo -TaskName $task.TaskName; "
    "$trigger = @($task.Triggers)[0]; "
    "$next = $null; "
    "if ($info -and $info.NextRunTime -and $info.NextRunTime.Year -gt 2000) { "
    "$next = $info.NextRunTime.ToString('yyyy-MM-ddTHH:mm:ss') }; "
    "$last = $null; "
    "if ($info -and $info.LastRunTime -and $info.LastRunTime.Year -gt 2000) { "
    "$last = $info.LastRunTime.ToString('yyyy-MM-ddTHH:mm:ss') }; "
    "$missed = 0; if ($info) { $missed = [int]$info.NumberOfMissedRuns }; "
    "$policy = $null; $awa = $false; $batt = $false; "
    "if ($task.Settings) { "
    "$mi = [int]$task.Settings.MultipleInstances; "
    "$policy = switch ($mi) { 0 { 'Parallel' } 1 { 'Queue' } "
    "2 { 'IgnoreNew' } 3 { 'StopExisting' } default { [string]$mi } }; "
    "$awa = [bool]$task.Settings.StartWhenAvailable; "
    "$batt = [bool]$task.Settings.DisallowStartIfOnBatteries }; "
    "$interval = $null; "
    "if ($trigger -and $trigger.Repetition -and $trigger.Repetition.Interval) { "
    "$interval = [string]$trigger.Repetition.Interval }; "
    "$start = $null; "
    "if ($trigger -and $trigger.StartBoundary) { "
    "$start = ([datetime]$trigger.StartBoundary).ToString('HH:mm') }; "
    "$items += [pscustomobject]@{ "
    "name = $task.TaskName; state = [string]$task.State; next_run = $next; "
    "last_run = $last; missed = $missed; policy = $policy; "
    "start_when_available = $awa; disallow_on_battery = $batt; "
    "interval = $interval; start = $start }; }; "
    "ConvertTo-Json -InputObject @($items) -Compress -Depth 3"
)


def normalize_interval(value: object) -> int:
    """Valide une fréquence de collecte (entier de 1 à 24 heures)."""
    try:
        # Les valeurs viennent du settings.json ou du JSON de l'interface :
        # leur type réel (int, str, float…) n'est connu qu'à l'exécution.
        interval = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError("La fréquence doit être un nombre entier d'heures.") from exc
    if not 1 <= interval <= 24:
        raise ValueError("La fréquence doit être comprise entre 1 et 24 heures.")
    return interval


def _valid_interval(value: object) -> int | None:
    try:
        return normalize_interval(value)
    except ValueError:
        return None


def load() -> dict:
    """Fréquence du profil actif (settings.json, sinon valeur par défaut)."""
    settings = config.load_settings()
    section = settings.get("schedule")
    interval = (
        _valid_interval(section.get("interval_hours"))
        if isinstance(section, dict)
        else None
    )
    return {
        "interval_hours": interval if interval is not None else DEFAULT_INTERVAL_HOURS,
        "profile": config.PROFILE_NAME,
        "configured": True,
    }


def save_interval(interval_hours: object) -> dict:
    """Enregistre la fréquence du profil actif dans son settings.json.

    Les tâches Windows ne sont pas touchées : elles ne changent qu'après
    « Appliquer la fréquence » (voir ``apply``).
    """
    interval = normalize_interval(interval_hours)
    settings = config.load_settings()
    settings["schedule"] = {"interval_hours": interval}
    config.SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = config.SETTINGS_FILE.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(config.SETTINGS_FILE)
    return {
        "interval_hours": interval,
        "profile": config.PROFILE_NAME,
        "configured": True,
    }


_DURATION_RE = re.compile(
    r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$"
)


def _parse_duration_hours(value: object) -> int | float | None:
    """Durée ISO 8601 -> heures : 'PT2H' = 2, 'PT90M' = 1.5, 'P1D' = 24."""
    if not isinstance(value, str):
        return None
    match = _DURATION_RE.fullmatch(value.strip().upper())
    if not match or not any(match.groups()):
        return None
    days, hours, minutes, seconds = match.groups()
    total = (
        float(days or 0) * 24
        + float(hours or 0)
        + float(minutes or 0) / 60
        + float(seconds or 0) / 3600
    )
    return int(total) if total.is_integer() else round(total, 4)


def _query_tasks() -> dict:
    """Interroge le Planificateur de tâches Windows (lecture seule)."""
    unavailable = {
        "checked": False,
        "applied": False,
        "tasks": [],
        "next_run": None,
        "interval_hours": None,
        "start_time": None,
    }
    if not IS_WINDOWS:
        return unavailable

    command = [
        "powershell",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        _TASKS_SCRIPT,
    ]
    try:
        result = subprocess.run(
            command,
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return unavailable
    if result.returncode != 0:
        return unavailable

    try:
        data = json.loads((result.stdout or "").strip() or "[]")
    except json.JSONDecodeError:
        return unavailable

    if isinstance(data, dict):
        data = [data]
    tasks = [
        {
            "name": str(item.get("name") or ""),
            "state": str(item.get("state") or ""),
            "next_run": str(item["next_run"]) if item.get("next_run") else None,
            "last_run": str(item["last_run"]) if item.get("last_run") else None,
            "missed_runs": int(item.get("missed") or 0),
            "multiple_instances": str(item.get("policy") or ""),
            "start_when_available": bool(item.get("start_when_available")),
            "disallow_on_battery": bool(item.get("disallow_on_battery")),
            "interval_hours": _parse_duration_hours(item.get("interval")),
            "start_time": str(item["start"]) if item.get("start") else None,
        }
        for item in (data if isinstance(data, list) else [])
        if isinstance(item, dict)
    ]
    next_runs = [task["next_run"] for task in tasks if task["next_run"]]
    intervals = [
        task["interval_hours"] for task in tasks if task["interval_hours"] is not None
    ]
    starts = [task["start_time"] for task in tasks if task["start_time"]]
    return {
        "checked": True,
        "applied": bool(tasks),
        "tasks": tasks,
        # Format ISO local (AAAA-MM-JJTHH:MM:SS) : comparable en texte.
        "next_run": min(next_runs) if next_runs else None,
        # Exécutions manquées : normalement 0 (les déclenchements passés ne
        # sont pas rejoués). Un compteur qui monte signale que le PC était
        # éteint/endormi ou que la tâche n'a pas pu démarrer.
        "missed_runs": sum(task["missed_runs"] for task in tasks),
        # Fréquence réellement programmée (déclencheurs) : permet de signaler
        # un écart avec le settings.json modifié sans « Appliquer la fréquence ».
        "interval_hours": (
            max(set(intervals), key=intervals.count) if intervals else None
        ),
        "start_time": min(starts) if starts else None,
    }


def tasks_status(force: bool = False) -> dict:
    """État réel des tâches planifiées (« GalliJobs Search - … »).

    Renvoie un dict :
        checked  : True si l'état a pu être lu (Windows + PowerShell) ;
        applied  : True si au moins une tâche est enregistrée ;
        tasks    : [{name, state, next_run, interval_hours, start_time}] ;
        next_run : prochaine exécution la plus proche (ISO local) ou None ;
        interval_hours : fréquence réellement programmée (heures) ou None ;
        start_time : plus petite heure de départ constatée (indicatif).

    ``force`` relit l'état sans passer par le cache (utilisé juste après
    « Appliquer la fréquence »).
    """
    global _tasks_cache, _tasks_cache_at

    now = time.monotonic()
    if (
        not force
        and _tasks_cache is not None
        and now - _tasks_cache_at < TASKS_CACHE_SECONDS
    ):
        return _tasks_cache

    _tasks_cache = _query_tasks()
    _tasks_cache_at = now
    return _tasks_cache


def profile_task(status: dict) -> dict | None:
    """Tâche Windows du profil actif dans un résultat de ``tasks_status()``."""
    name = TASK_PREFIX + config.PROFILE_NAME
    for item in status.get("tasks") or []:
        if isinstance(item, dict) and item.get("name") == name:
            return item
    return None


def paused() -> bool:
    """True si toutes les tâches planifiées sont désactivées (collectes en pause)."""
    tasks = tasks_status().get("tasks") or []
    if not tasks:
        return False
    return all(str(task.get("state", "")).lower() == "disabled" for task in tasks)


def set_paused(paused_flag: bool) -> tuple[bool, str]:
    """Désactive (pause) ou réactive les tâches « GalliJobs Search - … ».

    Les collectes déjà lancées ne sont pas interrompues : seules les
    prochaines exécutions sont suspendues. L'état est porté par les tâches
    Windows elles-mêmes (aucun fichier de réglage à maintenir).
    """
    if not IS_WINDOWS:
        return False, "La mise en pause des collectes nécessite Windows."

    verb = "Disable-ScheduledTask" if paused_flag else "Enable-ScheduledTask"
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$tasks = @(Get-ScheduledTask -TaskName '{TASK_PREFIX}*'); "
        "if ($tasks.Count -eq 0) { Write-Output 'NO_TASK'; exit 0 }; "
        "foreach ($task in $tasks) { "
        f"{verb} -TaskName $task.TaskName | Out-Null }}; "
        "Write-Output 'OK'"
    )
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                script,
            ],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"Impossible de modifier les tâches : {exc}"

    output = ((result.stdout or "") + (result.stderr or "")).strip()
    if "NO_TASK" in output:
        action = "mettre en pause" if paused_flag else "réactiver"
        return False, f"Aucune tâche planifiée : rien à {action}."
    if result.returncode != 0 or "OK" not in output:
        detail = output[-600:] or "erreur inconnue"
        return False, f"Impossible de modifier les tâches : {detail}"

    tasks_status(force=True)
    if paused_flag:
        return True, "Collectes en pause (tâches Windows désactivées)."
    return True, "Collectes réactivées."


def _ps(value: object) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def remove_profile_task(profile: str) -> tuple[bool, str]:
    """Supprime les tâches Windows d'un profil devenu inactif."""
    if not IS_WINDOWS:
        return False, "La modification des tâches Windows nécessite Windows."

    names = [TASK_PREFIX + profile, "JobSpy - " + profile]
    # Cas courant d'un profil jamais planifié : éviter un lancement PowerShell
    # inutile (l'interface doit répondre rapidement au clic Actif/Inactif).
    current_tasks = tasks_status()
    if current_tasks.get("checked"):
        existing = {
            str(task.get("name"))
            for task in (current_tasks.get("tasks") or [])
            if isinstance(task, dict)
        }
        if not any(name in existing for name in names):
            return True, "Aucune tâche planifiée à supprimer."

    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$names = @({', '.join(_ps(name) for name in names)}); "
        "$removed = 0; "
        "foreach ($name in $names) { "
        "if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { "
        "Unregister-ScheduledTask -TaskName $name -Confirm:$false; "
        "$removed++ } }; "
        "if ($removed -eq 0) { Write-Output 'NO_TASK' } else { Write-Output 'OK' }"
    )
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                script,
            ],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"Impossible de supprimer les tâches : {exc}"

    output = ((result.stdout or "") + (result.stderr or "")).strip()
    tasks_status(force=True)
    if "NO_TASK" in output:
        return True, "Aucune tâche planifiée à supprimer."
    if result.returncode != 0 or "OK" not in output:
        detail = output[-600:] or "erreur inconnue"
        return False, f"Impossible de supprimer les tâches : {detail}"
    return True, "Tâches planifiées du profil supprimées."


def apply(interval_hours: object | None = None) -> tuple[bool, str, dict]:
    """(Re)programme la tâche Windows du profil actif.

    ``interval_hours`` met d'abord à jour la fréquence du profil (None = on
    garde celle déjà enregistrée). Les autres profils ne sont pas touchés :
    leur tâche et leur chrono restent inchangés.
    """
    if interval_hours is not None:
        save_interval(interval_hours)
    schedule = load()

    if not profiles.is_profile_enabled(config.PROFILE_NAME):
        return (
            False,
            "Ce profil est inactif : activez-le avant d'appliquer une fréquence.",
            schedule,
        )

    if not IS_WINDOWS:
        return False, "La mise à jour des tâches Windows nécessite Windows.", schedule

    script = BASE_DIR / "Planifier_collecte.ps1"
    if not script.is_file():
        return False, f"Script introuvable : {script}", schedule

    command = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-Profils",
        config.PROFILE_NAME,
    ]
    try:
        result = subprocess.run(
            command,
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"Impossible de lancer le planificateur : {exc}", schedule

    output = (result.stdout or "").strip() or (result.stderr or "").strip()
    if result.returncode != 0:
        return (
            False,
            "La mise à jour de la tâche a échoué.\n" + output[-2000:],
            schedule,
        )
    return (
        True,
        f"Tâche de « {config.PROFILE_NAME} » reprogrammée "
        f"({schedule['interval_hours']} h, démarrage dans ~1 min).",
        schedule,
    )


def reset_after_manual(profiles_list: list[str]) -> tuple[bool, str]:
    """Recale le chrono des tâches après une collecte manuelle.

    La prochaine exécution de chaque profil lancé devient « maintenant + sa
    fréquence » (avec le décalage de 10 min entre profils). Seules les tâches
    **déjà programmées** sont recalées : une collecte manuelle ne crée pas de
    tâche pour un profil jamais planifié.
    """
    if not IS_WINDOWS:
        return False, "La mise à jour des tâches Windows nécessite Windows."

    current = tasks_status(force=True)
    existing = {
        str(task.get("name"))
        for task in (current.get("tasks") or [])
        if isinstance(task, dict)
    }
    selected = [
        name for name in profiles_list if TASK_PREFIX + name in existing
    ]
    if not selected:
        return True, "Aucune tâche planifiée à recaler."

    script = BASE_DIR / "Planifier_collecte.ps1"
    if not script.is_file():
        return False, f"Script introuvable : {script}"

    command = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-Profils",
        ",".join(selected),
        "-ResetChrono",
    ]
    try:
        result = subprocess.run(
            command,
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"Impossible de recaler la planification : {exc}"

    output = ((result.stdout or "") + (result.stderr or "")).strip()
    tasks_status(force=True)
    if result.returncode != 0:
        return False, "Le recalage des tâches a échoué.\n" + output[-1200:]
    return True, "Chrono réinitialisé : " + ", ".join(selected) + "."


def rename_task(old_slug: str, new_slug: str, bat_name: str) -> tuple[bool, str]:
    """Renomme la tâche Windows d'un profil renommé et repointe son .bat.

    L'action reprend le lanceur masqué (``Lancer_collecte_cachee.vbs``) quand il
    est présent, pour que la collecte planifiée reste sans fenêtre.
    Ne fait rien si le profil n'a pas de tâche planifiée. Renvoie
    (succès, message) ; le message est vide quand il n'y a rien à changer.
    """
    if not sys.platform.startswith("win"):
        return True, ""

    old_task = TASK_PREFIX + old_slug
    new_task = TASK_PREFIX + new_slug
    program = BASE_DIR / bat_name
    launcher = BASE_DIR / "Lancer_collecte_cachee.vbs"
    if launcher.is_file():
        execute = "wscript.exe"
        arguments = f'"{launcher}" "{program}"'
    else:
        execute = str(program)
        arguments = ""

    def ps(value: object) -> str:
        return "'" + str(value).replace("'", "''") + "'"

    action = "$task.Actions = @(New-ScheduledTaskAction -Execute $exe)"
    if arguments:
        action = (
            "$task.Actions = @(New-ScheduledTaskAction -Execute $exe "
            "-Argument $arg)"
        )

    script = "; ".join(
        (
            "$ErrorActionPreference = 'Stop'",
            f"$old = {ps(old_task)}",
            f"$new = {ps(new_task)}",
            f"$exe = {ps(execute)}",
            f"$arg = {ps(arguments)}",
            "$task = Get-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue",
            "if (-not $task) { Write-Output 'NO_TASK'; exit 0 }",
            action,
            "Register-ScheduledTask -TaskName $new -InputObject $task -Force | Out-Null",
            "Unregister-ScheduledTask -TaskName $old -Confirm:$false",
            "Write-Output 'RENAMED'",
        )
    )

    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                script,
            ],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"Tâche planifiée non mise à jour : {exc}"

    output = ((result.stdout or "") + (result.stderr or "")).strip()
    if "NO_TASK" in output:
        return True, ""
    if result.returncode != 0 or "RENAMED" not in output:
        detail = output[-600:] or "erreur inconnue"
        return (
            False,
            "La tâche planifiée n'a pas pu être renommée : cliquez sur "
            "« Appliquer la fréquence » pour la recréer.\n" + detail,
        )
    return True, f"Tâche planifiée « {new_task} » mise à jour."

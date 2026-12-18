"""update_helper.py — installation d'une mise à jour, hors de l'interface.

Lancé par :func:`updater.apply` dans un processus séparé (l'interface est
arrêtée pendant l'opération) : attend deux secondes, vérifie qu'aucune collecte
ne tourne, arrête le processus qui sert l'interface, lance l'installateur en
mode ``Update`` en **capturant sa sortie**, puis relance l'icône. Chaque étape
est écrite dans ``logs/update.log``.

Ce module remplace le script PowerShell généré pour l'orchestration : Python
capture les erreurs au lieu de laisser un lanceur sortir sans trace.
"""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

import run_state  # noqa: E402
import config  # noqa: E402
import dev_log  # noqa: E402
import updater  # noqa: E402

PORT = 8000
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0)


def log(message: str) -> None:
    """Ajoute une ligne horodatée au journal d'installation et au journal permanent."""
    dev_log.log(message)
    try:
        updater.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with updater.LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')}  {message}\n")
    except OSError:
        pass


def collection_holder() -> dict | None:
    """Collecte en cours (verrou de moins de six heures, PID vivant)."""
    return run_state.lock_holder()


def _listening_pids(port: int = PORT) -> list[int]:
    """PID à l'écoute du port, lus dans ``netstat`` (sans PowerShell)."""
    try:
        completed = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=20,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"netstat impossible : {exc}")
        return []
    pids: list[int] = []
    for line in completed.stdout.splitlines():
        parts = line.split()
        if len(parts) < 5 or not parts[0].upper().startswith("TCP"):
            continue
        if not parts[1].endswith(f":{port}") or parts[3].upper() != "LISTENING":
            continue
        try:
            pid = int(parts[4])
        except ValueError:
            continue
        if pid not in pids:
            pids.append(pid)
    return pids


def _port_free(port: int = PORT) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def stop_interface() -> None:
    """Arrête le processus qui sert l'interface (l'icône tourne dedans)."""
    for pid in _listening_pids():
        if pid == os.getpid():
            continue
        log(f"Arret de l'interface (PID {pid}).")
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                timeout=30,
                creationflags=CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log(f"taskkill impossible : {exc}")
    deadline = time.time() + 15
    while time.time() < deadline and not _port_free():
        time.sleep(0.25)
    log("Port 8000 libre." if _port_free() else "Port 8000 toujours occupe.")


def run_installer(installer: Path, install_dir: Path, version: str) -> int:
    """Lance l'installateur en mode Update et journalise toute sa sortie."""
    command = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(installer),
        "-Action",
        "Update",
        "-InstallDir",
        str(install_dir),
        "-RepoUrl",
        updater.ARCHIVE_URL,
        "-Silent",
        "-NoPause",
        "-NoLaunch",
    ]
    log("Installation de la version " + version + " : " + " ".join(command))
    try:
        process = subprocess.Popen(
            command,
            cwd=str(install_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
    except OSError as exc:
        log(f"Installateur non lance : {exc}")
        return 1
    if process.stdout is not None:
        for line in process.stdout:
            line = line.rstrip()
            if line:
                log("  " + line)
    code = process.wait()
    log(f"Installateur termine (code {code}).")
    return code


def relaunch() -> bool:
    """Relance l'icône (pythonw tray_app.py), sans fenêtre."""
    pythonw = BASE_DIR / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.is_file():
        log("pythonw introuvable : " + str(pythonw))
        return False
    try:
        subprocess.Popen(
            [str(pythonw), str(BASE_DIR / "tray_app.py")],
            cwd=str(BASE_DIR),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW | DETACHED_PROCESS,
        )
    except OSError as exc:
        log(f"Relance de l'icone impossible : {exc}")
        return False
    log("Icone relancee.")
    return True


def wait_listening(timeout: float = 60.0) -> bool:
    """Attend que l'interface réponde de nouveau sur le port."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _port_free():
            return True
        time.sleep(0.5)
    return False


def notify(text: str) -> None:
    """Boîte de dialogue Windows (le processus n'a pas de console)."""
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "GalliJobs Search", 0x40)
    except Exception:  # pragma: no cover - environnement sans interface
        pass


def clear_marker(marker: str) -> None:
    if not marker:
        return
    try:
        Path(marker).unlink(missing_ok=True)
    except OSError:
        pass


def journals() -> str:
    """Chemins des deux journaux, pour les messages d'erreur."""
    return (
        f"Journal : {updater.LOG_FILE}\n"
        f"Journal permanent : {config.DEV_LOG_FILE}"
    )


def preflight(installer: Path) -> list[str]:
    """Contrôles avant d'arrêter l'interface : rien ne doit rester cassé.

    Une installation ne commence que si l'installateur et l'environnement sont
    utilisables : sinon l'interface reste ouverte et le motif est journalisé.
    """
    problems: list[str] = []
    if not Path(installer).is_file():
        problems.append(f"installateur introuvable ({installer})")
    pythonw = BASE_DIR / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.is_file():
        problems.append(f"pythonw introuvable ({pythonw})")
    if not os.access(BASE_DIR, os.W_OK):
        problems.append(f"dossier non accessible en ecriture ({BASE_DIR})")
    return problems



def run(
    installer: Path,
    install_dir: Path,
    version: str,
    marker: str = "",
    delay: float = 2.0,
) -> int:
    """Applique la mise à jour : arrêt, installateur, relance.

    Renvoie 0 en cas de succès, le code de l'installateur sinon, et 4 quand une
    collecte est en cours (mise à jour reportée, rien n'est arrêté). ``delay``
    laisse à la page le temps d'afficher l'information avant l'arrêt.
    """
    log(f"Mise a jour {version} : lancement.")
    if delay > 0:
        time.sleep(delay)
    holder = collection_holder()
    if holder:
        log(f"Collecte en cours (PID {holder.get('pid')}) : mise a jour reportee.")
        clear_marker(marker)
        return 4
    problems = preflight(installer)
    if problems:
        # L'interface reste ouverte : mieux vaut ne rien faire que la tuer.
        log("Mise a jour annulee : " + " ; ".join(problems))
        clear_marker(marker)
        return 3
    log("Controles prealables : OK.")
    stop_interface()
    code = run_installer(installer, install_dir, version)
    relaunched = relaunch()
    listening = relaunched and wait_listening()
    if listening:
        log("Interface a l'ecoute sur http://127.0.0.1:8000/.")
    elif relaunched:
        log("Interface relancee, mais le port 8000 ne repond pas encore.")
    else:
        log("Interface non relancee.")
    if code != 0:
        notify(
            f"La mise a jour vers {version} a echoue.\n\n" + journals()
        )
    elif not listening:
        notify(
            f"La mise a jour vers {version} est installee, mais l'interface "
            f"n'a pas redemarre.\n\n" + journals()
        )
    clear_marker(marker)
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Installation d'une mise à jour GalliJobs Search."
    )
    parser.add_argument("--installer", required=True)
    parser.add_argument("--install-dir", required=True)
    parser.add_argument("--version", default="0.0.0")
    parser.add_argument("--marker", default="")
    args = parser.parse_args(argv)
    dev_log.setup()
    dev_log.log(f"update_helper demarre (version {args.version}).")
    return run(
        Path(args.installer),
        Path(args.install_dir),
        args.version,
        args.marker,
    )


if __name__ == "__main__":
    raise SystemExit(main())


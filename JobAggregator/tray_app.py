"""tray_app.py — icône de la barre des tâches pour l'interface GalliJobs Search.

Lance le serveur web en arrière-plan (aucune fenêtre) et affiche une icône
dans la zone de notification Windows :

    - double-clic (ou « Ouvrir les réglages ») : ouvre l'interface ;
    - « Mettre en pause » / « Reprendre les collectes » : désactive ou réactive
      les tâches planifiées « GalliJobs Search - … » (les collectes déjà
      lancées vont au bout) ;
    - « Quitter le serveur » : arrête l'interface et retire l'icône.

Lancement manuel :
    pythonw tray_app.py

Démarrage automatique à l'ouverture de session :
    powershell -ExecutionPolicy Bypass -File .\\Installer_demarrage_interface.ps1
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import threading
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

import config  # noqa: E402
import debug_log  # noqa: E402
import dev_log  # noqa: E402
import scheduling  # noqa: E402
import updater  # noqa: E402
import webapp  # noqa: E402

HOST = "127.0.0.1"
PORT = 8000
URL = f"http://{HOST}:{PORT}/"
TITLE = "GalliJobs Search"
ICON_FILE = BASE_DIR / "Img" / "Favicon.png"
LOG_FILE = config.LOG_DIR / "interface.log"

logger = logging.getLogger("tray")


def setup_logging() -> None:
    """Journal fichier : lancée avec pythonw, l'application n'a pas de console.

    Le journal de débogage reçoit les mêmes lignes quand il est activé : ce
    processus tourne en permanence, c'est là que se suivent les mises à jour et
    les erreurs de l'interface (les collectes ont le leur).
    """
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    # Journal permanent d'abord : si la suite échoue, la trace est déjà là.
    dev_path = dev_log.setup()
    dev_log.log(f"Interface : demarrage (version {updater.current_version()}).")
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug_log.enabled() else logging.INFO)
    if not any(isinstance(item, logging.FileHandler) for item in root.handlers):
        handler = logging.handlers.RotatingFileHandler(
            LOG_FILE, maxBytes=500_000, backupCount=2, encoding="utf-8"
        )
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(message)s", "%Y-%m-%d %H:%M:%S"
            )
        )
        root.addHandler(handler)
    debug_log.apply_setting(debug_log.enabled())
    logger.info("Journal permanent : %s", dev_path)


def show_message(text: str) -> None:
    """Boîte de dialogue Windows (l'application n'a pas de console)."""
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x00000040)
    except Exception:  # pragma: no cover - environnement sans interface
        print(text)


def open_settings(icon=None, item=None) -> None:
    webbrowser.open(URL)


def pause_label(item=None) -> str:
    return (
        "Reprendre les collectes"
        if scheduling.paused()
        else "Mettre les collectes en pause"
    )


def toggle_pause(icon=None, item=None) -> None:
    paused = scheduling.paused()
    ok, message = scheduling.set_paused(not paused)
    logger.info("Pause (%s) : %s (succès=%s)", not paused, message, ok)
    if icon is not None:
        try:
            icon.notify(message, TITLE)
        except Exception:  # pragma: no cover - notifications indisponibles
            pass


def quit_server(icon, item=None) -> None:
    logger.info("Arrêt demandé depuis l'icône.")
    webapp.stop_server()
    icon.stop()


def create_icon(image=None):
    """Construit l'icône et son menu (isolé pour les tests)."""
    import pystray

    if image is None:
        from PIL import Image

        image = Image.open(ICON_FILE)

    menu = pystray.Menu(
        pystray.MenuItem("Ouvrir les réglages", open_settings, default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(pause_label, toggle_pause),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quitter le serveur", quit_server),
    )
    return pystray.Icon("galliJobs", image, f"{TITLE} — {URL}", menu)


def main() -> int:
    try:
        import pystray  # noqa: F401
        from PIL import Image
    except ImportError:
        show_message(
            "Module manquant pour l'icône de la barre des tâches.\n\n"
            "Installe-le avec :\n    python -m pip install pystray pillow"
        )
        return 1

    setup_logging()
    os.environ["GALLIJOBS_TRAY"] = "1"
    logger.info(
        "Démarrage de l'interface (version %s, dossier %s).",
        updater.current_version(),
        BASE_DIR.parent,
    )

    try:
        server = webapp.start_server(HOST, PORT)
    except OSError as exc:
        logger.error("Serveur impossible : %s", exc)
        show_message(
            f"Impossible de démarrer l'interface sur {URL}\n\n{exc}\n\n"
            "Un serveur tourne peut-être déjà : arrêtez-le avant de relancer "
            "l'icône (ou ouvrez directement l'interface dans le navigateur)."
        )
        return 1

    threading.Thread(
        target=server.serve_forever, name="webapp-http", daemon=True
    ).start()
    logger.info("Serveur prêt sur %s", URL)

    icon = create_icon(Image.open(ICON_FILE))
    try:
        icon.run()
    finally:
        webapp.stop_server()
        server.server_close()
        logger.info("Interface arrêtée.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

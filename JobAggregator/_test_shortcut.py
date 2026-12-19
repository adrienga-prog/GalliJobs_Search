"""Vérification rapide de l'affichage console (lancement par raccourci).

Script de test manuel : il force la sortie standard en UTF-8 puis affiche
quelques caractères accentués, afin de vérifier qu'un démarrage via le
raccourci Windows (« GalliJobs Search.bat ») n'échoue pas sur l'encodage
cp1252 quand la console est redirigée.
"""

from __future__ import annotations

import sys


def configure_console() -> None:
    """Force la console en UTF-8 lorsque le flux le permet.

    « reconfigure » n'est exposé que par les flux texte (io.TextIOWrapper) :
    on récupère la méthode dynamiquement, comme dans main.py, ce qui évite
    l'erreur de typage sur sys.stdout (TextIO) tout en restant compatible
    avec tout flux qui la propose (redirection, pytest, interface web).
    """
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def main() -> int:
    configure_console()
    print("Test du raccourci : accents é à ç ù — encodage OK.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

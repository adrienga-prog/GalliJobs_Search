"""main.py — Point d'entrée de GalliJobs Search.

Pipeline actuel :
    1. collecte (collector.py)                     → data/jobs_raw.csv
    2. déduplication inter-plateformes (dedup.py)  → data/jobs_deduped.csv
    3. filtrage des offres (filters.py)
    4. scoring (scoring.py)
    5. suivi des offres vues (seen.py)
    6. envoi Discord (discord_sender.py)           → data/jobs_filtered.csv
                                                     + data/jobs_seen.json

Lancement :
    python main.py                       # pipeline complet + envoi Discord
    python main.py --profile exemple     # autre profil de recherche
    python main.py --discord-test        # message de test puis arrêt
    python main.py --sites indeed --terms "3D Artist" --results 5
    python main.py --reuse-raw           # rejoue le pipeline sans re-collecter
"""

from __future__ import annotations

import argparse
import atexit
import json
import logging
import logging.handlers
import os
import sys
from pathlib import Path

import pandas as pd

import activity
import collector
import config
import custom_sources
import debug_log
import dev_log
import dedup
import discord_sender
import filters
import geo_filter
import profiles
import run_history
import run_state
import run_summary
import scoring
import seen

logger = logging.getLogger(__name__)

PROGRESS_ENV = "JOBSPY_PROGRESS_FILE"


def _progress_file() -> Path | None:
    """Fichier de progression fourni par l'interface web (None hors interface)."""
    value = os.environ.get(PROGRESS_ENV, "").strip()
    # Hors interface web (tâche planifiée, lancement manuel), on écrit quand
    # même la progression : le panneau « Collecte » peut ainsi la lire.
    return Path(value) if value else config.DATA_DIR / "webapp_progress.json"


def _report_progress(
    path: Path | None, step: int, total: int, label: str, done: bool = False
) -> None:
    """Publie l'étape en cours pour l'interface (fichier JSON minuscule).

    L'écriture est atomique quand c'est possible ; si le fichier est
    momentanément verrouillé (antivirus), une écriture directe suffit : il ne
    sert qu'à l'affichage et une lecture partielle est ignorée par l'interface.
    """
    if path is None:
        return
    payload = json.dumps(
        {"step": step, "total": total, "label": label, "done": done},
        ensure_ascii=False,
    )
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(payload + "\n", encoding="utf-8")
        temporary.replace(path)
        return
    except OSError:
        pass

    try:
        path.write_text(payload + "\n", encoding="utf-8")
    except OSError:
        pass
    try:
        temporary.unlink(missing_ok=True)
    except OSError:
        pass


def ensure_directories() -> None:
    """Crée les dossiers data/ et logs/ s'ils n'existent pas."""
    for directory in (config.DATA_DIR, config.LOG_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def log_uncaught_exception(exc_type, exc_value, traceback) -> None:
    """Journalise les erreurs non gérées avant de laisser Python les afficher."""
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, traceback)
        return
    logger.critical(
        "Exception non gérée",
        exc_info=(exc_type, exc_value, traceback),
    )
    try:
        run_state.finish_current(
            returncode=1,
            error=f"{exc_type.__name__}: {exc_value}",
        )
    except Exception:  # noqa: BLE001 - le hook ne doit jamais masquer l'erreur
        pass
    sys.__excepthook__(exc_type, exc_value, traceback)


def setup_logging() -> None:
    """Configure les logs : console, aggregator.log et debug.log si activé.

    Les logs internes de JobSpy remontent aussi dans ces sorties, ce qui
    facilite le diagnostic quand un site échoue. Le journal de débogage est
    activé depuis le header de l'interface ou avec JOBSPY_DEBUG=1.
    """
    # Évite un plantage si la sortie console ne sait pas encoder un caractère
    # (par exemple quand la sortie est redirigée en cp1252 sous Windows).
    # « reconfigure » n'est exposé que par les flux texte (io.TextIOWrapper) :
    # on récupère la méthode dynamiquement, ce qui évite l'erreur de typage
    # sur sys.stdout (TextIO) tout en restant compatible avec tout flux qui
    # la propose (redirection, pytest, interface web).
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        try:
            reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            pass

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)

    file_handler = logging.handlers.RotatingFileHandler(
        config.LOG_FILE,
        maxBytes=1_000_000,  # 1 Mo, puis rotation
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)

    handlers: list[logging.Handler] = [console_handler, file_handler]
    debug_enabled = debug_log.enabled()
    if debug_enabled:
        debug_log.ensure_log()
        debug_handler = logging.handlers.RotatingFileHandler(
            debug_log.LOG_FILE,
            maxBytes=5_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        debug_handler.setLevel(logging.DEBUG)
        debug_handler.setFormatter(formatter)
        handlers.append(debug_handler)

    # Les lignes « job … timed out » de JobSpy sont résumées par collector.py :
    # on les retire des sorties pour garder des journaux lisibles.
    detail_timeout_filter = activity.JobspyDetailTimeoutFilter()
    for handler in handlers:
        handler.addFilter(detail_timeout_filter)

    logging.basicConfig(
        level=logging.DEBUG if debug_enabled else logging.INFO,
        handlers=handlers,
        force=True,  # on impose notre configuration
    )
    # Journal permanent (logdev_temp/) : après basicConfig, qui remplace les
    # handlers racine. Une collecte qui plante laisse ainsi sa trace.
    dev_log.setup()
    sys.excepthook = log_uncaught_exception

    if debug_enabled:
        logger.info("Journal de débogage activé : %s", debug_log.LOG_FILE)
        logger.debug(
            "Système | Python %s | plateforme %s | dossier %s",
            sys.version.split()[0],
            sys.platform,
            Path.cwd(),
        )
    else:
        logger.info("Journal de débogage désactivé.")


def parse_args() -> argparse.Namespace:
    """Options en ligne de commande (toutes ont une valeur par défaut via config.py)."""
    parser = argparse.ArgumentParser(
        description="GalliJobs Search — agrégateur personnel d'offres d'emploi, tous métiers."
    )
    parser.add_argument(
        "--profile",
        default=os.environ.get("JOBSPY_PROFILE"),
        help=(
            "Profil de recherche (dossier data/profiles/<profil>). "
            "Défaut : profil actif, sinon le premier profil disponible."
        ),
    )
    parser.add_argument(
        "--sites",
        nargs="+",
        default=None,
        help="Sites à interroger (défaut : réglages du profil)",
    )
    parser.add_argument(
        "--terms",
        nargs="+",
        default=None,
        help="Termes de recherche (défaut : réglages du profil)",
    )
    parser.add_argument(
        "--results",
        type=int,
        default=None,
        help="Offres demandées par site et par recherche (défaut : profil)",
    )
    parser.add_argument(
        "--reuse-raw",
        action="store_true",
        help=(
            "Ne pas collecter : repartir de data/jobs_raw.csv existant. "
            "Pratique pour retester les étapes suivantes sans attendre la collecte."
        ),
    )
    parser.add_argument(
        "--discord-test",
        action="store_true",
        help="Envoie un message de test sur Discord puis s'arrête.",
    )
    return parser.parse_args()


def load_raw_jobs() -> pd.DataFrame | None:
    """Relit data/jobs_raw.csv (option --reuse-raw). None si le fichier pose problème."""
    if not config.JOBS_RAW_CSV.exists():
        logger.error(
            "Fichier introuvable : %s. Lancez d'abord une collecte sans --reuse-raw.",
            config.JOBS_RAW_CSV,
        )
        return None

    try:
        return pd.read_csv(config.JOBS_RAW_CSV)
    except pd.errors.EmptyDataError:
        logger.error(
            "Fichier vide : %s. Relancez une collecte.", config.JOBS_RAW_CSV
        )
        return None


def export_csv(jobs: pd.DataFrame, path: Path, label: str) -> None:
    """Enregistre un DataFrame en CSV (utf-8-sig = accents corrects dans Excel)."""
    if jobs.empty:
        logger.warning("Aucune offre à exporter : %s n'a pas été modifié.", path)
        return

    jobs.to_csv(path, index=False, encoding="utf-8-sig")
    logger.info("%s offre(s) %s exportée(s) vers %s", len(jobs), label, path)


def print_summary(
    raw_jobs: pd.DataFrame,
    deduped_jobs: pd.DataFrame,
    scored_jobs: pd.DataFrame,
) -> None:
    """Affiche un petit résumé lisible dans la console."""
    print("\n=== Résumé ===")

    if raw_jobs.empty:
        print("Aucune offre collectée.\n")
        return

    counts = raw_jobs["site"].value_counts()
    for site, count in counts.items():
        print(f"{site:<12} {count:>4} offre(s) brute(s)")

    removed = len(raw_jobs) - len(deduped_jobs)
    rejected = len(deduped_jobs) - len(scored_jobs)
    print(f"{'TOTAL':<12} {len(raw_jobs):>4} offre(s) brutes")
    print(
        f"\nAprès déduplication : {len(deduped_jobs)} offre(s) "
        f"({removed} doublon(s) supprimé(s))"
    )
    print(
        f"Après filtrage et distance : {len(scored_jobs)} offre(s) retenue(s) "
        f"({rejected} rejetée(s))"
    )

    if not scored_jobs.empty:
        print(
            f"Scores : max {int(scored_jobs['score'].max())} | "
            f"médiane {scored_jobs['score'].median():.0f} | "
            f"min {int(scored_jobs['score'].min())}"
        )

        if "seen_status" in scored_jobs.columns:
            statuses = scored_jobs["seen_status"].value_counts()
            print(
                f"Suivi : {statuses.get('nouvelle', 0)} nouvelle(s) | "
                f"{statuses.get('repostee', 0)} repostée(s) | "
                f"{statuses.get('deja_vue', 0)} déjà vue(s)"
            )

        preview_columns = [
            column
            for column in ("score", "title", "company", "seen_status")
            if column in scored_jobs.columns
        ]
        if preview_columns:
            print("\nAperçu des 10 meilleures offres :")
            print(scored_jobs[preview_columns].head(10).to_string(index=False))
    print()


def main() -> None:
    args = parse_args()
    ensure_directories()
    setup_logging()
    logger.debug("Arguments : %s", vars(args))

    profiles.ensure_profiles()
    requested = args.profile or profiles.load_active_profile()
    if not requested:
        available = profiles.list_profiles()
        requested = available[0] if available else config.DEFAULT_PROFILE
    args.profile = profiles.ensure_profile(requested)
    config.set_profile(args.profile)
    # Journal d'activité du profil : capture les avertissements et erreurs
    # importants du pipeline (APEC/DataDome, HTTP 4xx/5xx, Discord, etc.).
    activity.attach_logger(config.PROFILE_NAME)
    # Un seul passage de collecte à la fois : une tâche planifiée qui démarre
    # pendant une autre collecte attend son tour au lieu de se chevaucher.
    acquired, holder = run_state.acquire_lock(
        config.PROFILE_NAME,
        wait_seconds=float(getattr(config, "COLLECT_LOCK_WAIT_SECONDS", 900)),
    )
    if not acquired:
        logger.warning(
            "Collecte ignorée : une autre collecte est en cours (profil %s, "
            "PID %s depuis %s).",
            (holder or {}).get("profile") or "?",
            (holder or {}).get("pid") or "?",
            (holder or {}).get("started_display") or "?",
        )
        return
    atexit.register(run_state.release_lock)
    # Collecte lancée hors interface (tâche planifiée ou main.py manuel) :
    # on publie son état pour que le panneau « Collecte » puisse l'afficher.
    # Une collecte lancée par l'interface possède déjà son propre suivi RUN.
    if not os.environ.get("GALLIJOBS_WEBAPP_RUN", "").strip():
        run_state.begin(config.PROFILE_NAME)
        atexit.register(run_state.finish_current)
    run_summary.clear()
    filters.reload_settings()

    steps = [
        "Déduplication des offres",
        "Filtrage métier",
        "Filtre de distance",
        "Descriptions LinkedIn manquantes",
        "Filtrage après descriptions",
        "Scoring des offres",
        "Suivi des offres vues",
        "Envoi Discord",
    ]
    if not args.reuse_raw:
        steps.insert(0, "Collecte des offres")
    total = len(steps)
    progress_file = _progress_file()
    step_index = 0

    def begin_step(label: str) -> None:
        """Journalise et publie l'étape en cours (numérotée)."""
        nonlocal step_index
        step_index += 1
        logger.info("=== Étape %s/%s : %s ===", step_index, total, label)
        _report_progress(progress_file, step_index, total, label)

    sites = args.sites or config.SITES
    terms = args.terms or config.SEARCH_TERMS
    results = args.results if args.results is not None else config.RESULTS_WANTED

    logger.info("Profil actif : %s (%s)", config.PROFILE_NAME, config.PROFILE_DIR)
    logger.info("=== Début du profil %s ===", config.PROFILE_NAME)
    logger.debug(
        "Configuration de collecte | sites=%s | termes=%s | résultats=%s | "
        "délai=%.1f s",
        sites,
        terms,
        results,
        config.SEARCH_DELAY_SECONDS,
    )

    if args.discord_test:
        logger.info("=== Test Discord ===")
        success = discord_sender.send_test_message()
        if success:
            logger.info("Test Discord réussi.")
        else:
            logger.error("Test Discord échoué (voir les logs ci-dessus).")
        return

    if args.reuse_raw:
        logger.info(
            "Collecte ignorée (--reuse-raw) : lecture de %s", config.JOBS_RAW_CSV
        )
        raw_jobs = load_raw_jobs()
        if raw_jobs is None:
            return
        logger.info("%s offre(s) brute(s) relue(s).", len(raw_jobs))
    else:
        begin_step("Collecte des offres")
        logger.info("Sites : %s", ", ".join(sites))
        logger.info("Termes : %s", ", ".join(terms))
        logger.info(
            "Descriptions complètes : toujours téléchargées "
            "(sites compatibles + fallback LinkedIn)."
        )
        try:
            raw_jobs = collector.collect_all(
                sites=sites,
                terms=terms,
                results_wanted=results,
            )
        finally:
            # Les fenêtres Edge ouvertes pour APEC / Jooble n'ont plus
            # d'utilité après la collecte, même si une source a échoué.
            custom_sources.close_apec_browser()
            custom_sources.close_jooble_browser()
        export_csv(raw_jobs, config.JOBS_RAW_CSV, "brute(s)")

    begin_step("Déduplication des offres")
    deduped_jobs = dedup.dedupe_jobs(raw_jobs)
    export_csv(deduped_jobs, config.JOBS_DEDUPED_CSV, "unique(s)")

    begin_step("Filtrage métier")
    filtered_business_jobs = filters.filter_jobs(deduped_jobs)

    begin_step("Filtre de distance")
    distance_jobs = geo_filter.apply_distance_filter(filtered_business_jobs)

    begin_step("Descriptions LinkedIn manquantes")
    enriched_jobs = collector.enrich_missing_descriptions(distance_jobs)

    # Les descriptions (et le contrat) récupérés après coup peuvent révéler un
    # critère exclu (stage, intérim...) ou un mot-clé hors sujet : on rejoue
    # le filtre métier pour ne pas envoyer ces offres.
    begin_step("Filtrage après descriptions")
    filtered_jobs = filters.filter_jobs(enriched_jobs)

    begin_step("Scoring des offres")
    scored_jobs = scoring.score_jobs(filtered_jobs)

    begin_step("Suivi des offres vues")
    tracked_jobs, seen_data = seen.mark_and_update(scored_jobs)
    export_csv(tracked_jobs, config.JOBS_FILTERED_CSV, "retenue(s) et suivie(s)")

    if "seen_status" in tracked_jobs.columns:
        fresh_jobs = tracked_jobs[
            tracked_jobs["seen_status"].isin(
                (seen.STATUS_NEW, seen.STATUS_REPOSTED)
            )
        ]
        for _, row in fresh_jobs.iterrows():
            status = str(row.get("seen_status") or "")
            label = (
                "Nouvelle annonce"
                if status == seen.STATUS_NEW
                else "Annonce republiée"
            )
            title = str(row.get("title") or "Sans titre").strip()
            company = str(row.get("company") or "").strip()
            summary = f"{label} : {title}"
            if company:
                summary += f" — {company}"
            details = "\n".join(
                part
                for part in (
                    summary,
                    str(row.get("location") or "").strip(),
                    str(row.get("job_url") or "").strip(),
                )
                if part
            )
            activity.record(
                "INFO",
                "seen",
                summary,
                details,
                profile=config.PROFILE_NAME,
            )

    print_summary(raw_jobs, deduped_jobs, tracked_jobs)

    begin_step("Envoi Discord")
    sent_ok, sent_count, failed_count = discord_sender.send_new_jobs(tracked_jobs)
    if sent_ok:
        seen.save_seen(seen_data)
        if sent_count or failed_count:
            print(
                f"\nDiscord : {sent_count} offre(s) envoyée(s), "
                f"{failed_count} échec(s)."
            )
        if failed_count:
            logger.warning(
                "Discord : %s offre(s) marquée(s) vue(s) malgré l'échec "
                "d'envoi (voir data/jobs_filtered.csv).",
                failed_count,
            )
    else:
        logger.error(
            "Discord : envoi impossible. Historique non mis à jour : "
            "les offres nouvelles seront retentées au prochain passage."
        )

    statuses = (
        tracked_jobs["seen_status"].fillna("").astype(str)
        if "seen_status" in tracked_jobs.columns
        else pd.Series("", index=tracked_jobs.index)
    )
    new_count = int((statuses == seen.STATUS_NEW).sum())
    reposted_count = int((statuses == seen.STATUS_REPOSTED).sum())
    already_seen_count = int((statuses == seen.STATUS_ALREADY_SEEN).sum())
    status_candidates = new_count + reposted_count
    if {"seen_status", "score"}.issubset(tracked_jobs.columns):
        scores = pd.to_numeric(tracked_jobs["score"], errors="coerce")
        candidates_above_score = int(
            (
                statuses.isin(discord_sender.SEND_STATUSES)
                & (scores >= config.DISCORD_MIN_SCORE)
            ).sum()
        )
    else:
        candidates_above_score = status_candidates
    below_min_score = max(0, status_candidates - candidates_above_score)

    sites_count: dict[str, int] = {}
    if "site" in raw_jobs.columns:
        sites_count = {
            str(site): int(count)
            for site, count in raw_jobs["site"].value_counts().items()
        }

    run_summary.write(
        config.PROFILE_NAME,
        {
            "offers_found": len(raw_jobs),
            "duplicates_removed": max(0, len(raw_jobs) - len(deduped_jobs)),
            "offers_after_dedup": len(deduped_jobs),
            "offers_after_business_filter": len(filtered_business_jobs),
            "offers_rejected_business": max(
                0, len(deduped_jobs) - len(filtered_business_jobs)
            ),
            "offers_after_distance": len(distance_jobs),
            "offers_rejected_distance": max(
                0, len(filtered_business_jobs) - len(distance_jobs)
            ),
            "offers_after_filters": len(filtered_jobs),
            "offers_scored": len(scored_jobs),
            "offers_retained": len(tracked_jobs),
            "new_offers": new_count,
            "reposted_offers": reposted_count,
            "already_seen": already_seen_count,
            "discord_candidates": status_candidates,
            "discord_candidates_above_min_score": candidates_above_score,
            "below_min_score": below_min_score,
            "discord_sent": sent_count,
            "discord_failed": failed_count,
            "discord_min_score": config.DISCORD_MIN_SCORE,
            "sites": sites_count,
        },
    )

    # Journal cumulatif des collectes (panneau « Historique » de l'interface) :
    # run_summary.json est écrasé à chaque passage, ce fichier s'ajoute.
    run_history.record(
        config.PROFILE_NAME,
        {
            "offers_found": len(raw_jobs),
            "offers_retained": len(tracked_jobs),
            "new_offers": new_count,
            "reposted_offers": reposted_count,
            "discord_sent": sent_count,
            "discord_failed": failed_count,
        },
    )

    _report_progress(progress_file, total, total, "Terminé", done=True)
    logger.info("Fin du pipeline.")
    if not raw_jobs.empty and "site" in raw_jobs.columns:
        logger.info(
            "Répartition brute par site : %s",
            raw_jobs["site"].value_counts().to_dict(),
        )
    logger.info(
        "Bilan | profil=%s | brutes=%s | dédupliquées=%s | filtrées=%s | "
        "scorées=%s | retenues=%s | Discord envoyées=%s | échecs=%s",
        config.PROFILE_NAME,
        len(raw_jobs),
        len(deduped_jobs),
        len(filtered_jobs),
        len(scored_jobs),
        len(tracked_jobs),
        sent_count,
        failed_count,
    )
    logger.info("=== Fin du profil %s ===", config.PROFILE_NAME)


if __name__ == "__main__":
    main()

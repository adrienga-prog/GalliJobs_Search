"""corpus_keywords.py — mots-clés appris dans les offres déjà collectées.

Deuxième étage de l'option B : les offres du profil actif
(`data/profiles/<profil>/jobs_deduped.csv`) contiennent déjà le vocabulaire
du métier. On y cherche les groupes de mots qui reviennent d'une annonce à
l'autre, en se limitant aux offres qui correspondent aux termes de recherche.

Le filtrage est le cœur du module, sans lui la description produit du bruit
(noms d'entreprises, villes, phrases de syndicats de recrutement) :

    - les intitulés passent avant les descriptions : une annonce de maçon qui
      mentionne « permis B » ne parle pas du métier de livreur ;
    - titres pesés trois fois plus que les descriptions, elles-mêmes
      tronquées à 800 caractères (la fin d'une annonce est du remplissage) ;
    - groupes de 1 à 3 mots dans les titres, de 2 à 3 mots dans les
      descriptions (« permis b », « poids lourd » : un mot seul y est trop
      générique) ; l'annonce est découpée en phrases et en énumérations, donc
      un groupe ne traverse ni un point ni une virgule ;
    - entreprises, villes, mentions de contrat et formules de recrutement
      (« rejoignez-nous », « première expérience »…) écartées ;
    - vocabulaire présent dans plus de 60 % des offres écarté (générique) ;
    - vocabulaire au moins une fois et demie plus fréquent dans les offres du
      métier que dans les autres (spécificité) ;
    - groupes déjà couverts par les termes de recherche, intitulés propres à
      une seule entreprise, puis sous-groupes d'un groupe retenu : écartés.

Aucun appel réseau, aucune dépendance nouvelle : le fichier CSV suffit et la
fonction renvoie [] proprement quand le profil n'a pas encore d'offres.
L'analyse porte sur un échantillon régulier des annonces (400 au plus) pour
que le bouton réponde en moins d'une seconde.
"""

from __future__ import annotations

import csv
import logging
import re
from collections import Counter
from pathlib import Path

import lexicon
from dedup import normalize_text

logger = logging.getLogger(__name__)

# Fichiers lus, dans l'ordre de préférence (dédupliqué d'abord).
CORPUS_NAMES = ("jobs_deduped.csv", "jobs_raw.csv")

MAX_SUGGESTIONS = 10
MAX_NGRAM = 3
TITLE_WEIGHT = 3
DESCRIPTION_CHARS = 800
MAX_ROWS = 5000  # au-delà, on échantillonne : l'interface reste réactive
MAX_DOCUMENTS = 400  # annonces analysées (échantillon régulier, reproductible)
MAX_SEGMENTS = 30  # phrases retenues par champ (les premières suffisent)

MIN_DOCUMENTS = 2  # offres correspondantes nécessaires pour apprendre
MIN_REPEAT = 2  # un groupe de mots doit revenir dans 2 offres
MAX_BOILERPLATE = 0.6  # au-delà, le groupe est générique
MIN_SPECIFICITY = 1.5  # fréquence relative minimale vs les autres offres
MIN_CONTENT_LENGTH = 4  # au moins un mot porteur de ce gabarit
MAX_SPECIFIC_CANDIDATES = 300  # candidats examinés pour la spécificité

# Intitulé maison : au moins 3 offres, toutes de la même entreprise.
MIN_COMPANY_DOCUMENTS = 3
MAX_COMPANY_SHARE = 0.9

# Mots vides : jamais retenus, et ils ne comptent pas comme mot porteur.
STOPWORDS = frozenset(
    """
    a ai au aux avec ce ces cet cette chaque chez comme dans de des du elle en
    est et eux il ils je la le les leur leurs lui ma mais me meme mes moi mon
    ne nos notre nous on ou par pas pour qu que qui sa se ses son sur ta te tes
    toi ton tu un une vos votre vous y ainsi alors apres aussi autre avant bien
    car donc deux dont encore entre fois hors ici jusque lors plus peut peu
    sans selon si soit sont sous tout tous tres trop une vers via voici voila
    etre avoir fait faire sera seront ete etait avez avons ont
    l d c j m n s t qu
    """.split()
)

# Mentions de contrat et de statut : présentes partout, donc inutiles.
CONTRACT_WORDS = frozenset(
    """
    cdi cdd ctt interim interimaire stage alternance alternant apprenti
    apprentissage professionnalisation freelance vacataire saisonnier temps
    partiel plein h f hf hommes femmes mixte poste postes offre offres
    recrute recrutons recherche recherchons recherche une un des nos notre
    salaire horaire mensuel annuel brut net prime primes avantages mutuelle
    tickets restaurant dejeuner transport remboursement
    """.split()
)

# Remplissage des annonces : ni le poste ni la compétence, donc jamais retenu.
FILLER_WORDS = frozenset(
    """
    acteur majeur leader groupe filiale societe entreprise secteur croissance
    ambition rejoindre rejoignez proposons motive motivee dynamique rigoureux
    rigoureuse autonome polyvalent polyvalente implique impliquee processus
    bienveillance diversite inclusion
    serez sera etes aurez devez pourrez souhaitez assurez participez effectuez
    realisez garantissez veillez gerez accueillez conseillez
    premiere experience exigee exige souhaitee souhaite appreciee apprecie
    idealement notamment minimum bon bonne fonctionnement connaissance
    connaissances maitrise capacite niveau divers plusieurs quotidien
    quotidiennement rigueur motivation envie activites taches assurer
    """.split()
)

# Colonnes lues dans le CSV.
TEXT_COLUMNS = ("title", "description")
FILTER_COLUMNS = ("company", "location")

# Séparateurs de phrases et d'énumérations dans une annonce.
SEGMENT_SEPARATORS = re.compile(r"[.;:!?,|()\[\]{}\"«»\n\r\t]+")


def corpus_path(profile_dir: Path | None = None) -> Path | None:
    """Fichier d'offres du profil actif, ou None s'il n'y en a pas encore."""
    if profile_dir is None:
        import config  # import tardif : le module reste utilisable seul

        profile_dir = getattr(config, "PROFILE_DIR", None)
    if not profile_dir:
        return None
    for name in CORPUS_NAMES:
        path = Path(profile_dir) / name
        if path.is_file():
            return path
    return None


def load_rows(profile_dir: Path | None = None) -> list[dict[str, str]]:
    """Offres du profil (colonnes utiles seulement) ; [] si fichier absent."""
    path = corpus_path(profile_dir)
    if path is None:
        return []
    columns = TEXT_COLUMNS + FILTER_COLUMNS
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows: list[dict[str, str]] = []
            for row in csv.DictReader(handle):
                rows.append({column: (row.get(column) or "") for column in columns})
                if len(rows) >= MAX_ROWS:
                    break
            return rows
    except (OSError, csv.Error, UnicodeDecodeError) as error:
        logger.warning("Offres illisibles (%s) : %s", path, error)
        return []


def _is_meaningful(tokens: list[str]) -> bool:
    """Un groupe de mots doit porter au moins un mot de contenu."""
    return any(
        len(token) >= MIN_CONTENT_LENGTH and not token.isdigit() for token in tokens
    )


def _phrases(text: str, sizes: tuple[int, ...]) -> list[str]:
    """Groupes de `sizes` mots consécutifs, sans mot vide ni mention de contrat.

    L'annonce est d'abord découpée en phrases et en énumérations : un groupe
    de mots ne traverse jamais un point ni une virgule (« Grande distribution.
    Manutention légère » ne doit pas produire « grande distribution
    manutention »).
    """
    phrases: list[str] = []
    segments = list(dict.fromkeys(SEGMENT_SEPARATORS.split(str(text or ""))))
    for segment in segments[:MAX_SEGMENTS]:
        tokens = normalize_text(segment).split()
        for size in sizes:
            for start in range(len(tokens) - size + 1):
                window = tokens[start : start + size]
                if any(
                    token in STOPWORDS
                    or token in CONTRACT_WORDS
                    or token in FILLER_WORDS
                    for token in window
                ):
                    continue
                if not _is_meaningful(window):
                    continue
                phrases.append(" ".join(window))
    return phrases


def _wanted(terms: list[str]) -> tuple[list[str], list[str]]:
    """Termes normalisés et mots déjà couverts (termes + variantes de genre).

    Les termes faits uniquement de mots vides (« de la ») sont écartés : ils
    apparaîtraient dans presque toutes les annonces et ne filtreraient rien.
    """
    normalized = [" ".join(normalize_text(str(term)).split()) for term in terms]
    normalized = [
        term
        for term in normalized
        if term
        and any(
            token not in STOPWORDS
            and token not in CONTRACT_WORDS
            and token not in FILLER_WORDS
            for token in term.split()
        )
    ]
    tokens: list[str] = []
    for term in normalized:
        for word in term.split():
            for candidate in [word, *lexicon.variants(word)]:
                if candidate not in tokens:
                    tokens.append(candidate)
    return normalized, tokens


def _word_covered(token: str, tokens: list[str]) -> bool:
    """Un mot déjà présent, au pluriel près, ou un fragment de celui-ci.

    « conductrice » est couvert par « conducteur », et « trice » — écriture
    « Conducteur/trice » — par « conductrice ».
    """
    for other in tokens:
        if lexicon.token_match(token, other):
            return True
        if len(token) >= 4 and len(other) >= len(token) + 2 and other.endswith(token):
            return True
    return False


def _covered(phrase: str, tokens: list[str]) -> bool:
    """Vrai si les termes de recherche suffisent déjà à couvrir ce groupe."""
    meaningful = [
        token
        for token in phrase.split()
        if token not in STOPWORDS and token not in CONTRACT_WORDS
    ]
    if not meaningful:
        return True
    return all(_word_covered(token, tokens) for token in meaningful)


def _informative(phrase: str, covered_tokens: list[str]) -> bool:
    """Le groupe doit apporter au moins un mot que les termes ne couvrent pas.

    « permis b », « poids lourd », « conducteur routier » apportent quelque
    chose ; « chauffeur livreur vl » et « conducteur conductrice » non.
    """
    for token in phrase.split():
        if token in STOPWORDS or token in CONTRACT_WORDS or token in FILLER_WORDS:
            continue
        if _word_covered(token, covered_tokens):
            continue
        if len(token) >= MIN_CONTENT_LENGTH and not token.isdigit():
            return True
    return False


def _excluded_tokens(rows: list[dict[str, str]]) -> set[str]:
    """Mots des entreprises et des villes : ils ne décrivent pas le métier."""
    tokens: set[str] = set()
    for row in rows:
        for column in FILTER_COLUMNS:
            tokens.update(normalize_text(row.get(column)).split())
    return {token for token in tokens if len(token) >= 3}


def _sample(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Échantillon régulier et reproductible : les statistiques restent justes."""
    if len(rows) <= MAX_DOCUMENTS:
        return rows
    step = len(rows) / MAX_DOCUMENTS
    return [rows[int(index * step)] for index in range(MAX_DOCUMENTS)]


def _one_company(counts: Counter[str] | None, total: int) -> bool:
    """Vrai si le groupe ne vient que d'une entreprise (intitulé maison)."""
    if total < MIN_COMPANY_DOCUMENTS or not counts:
        return False
    return max(counts.values()) / total >= MAX_COMPANY_SHARE


def suggestions(
    terms: list[str],
    profile_dir: Path | None = None,
    limit: int = MAX_SUGGESTIONS,
) -> list[str]:
    """Mots-clés appris dans les offres correspondant aux termes de recherche.

    Renvoie [] si le profil n'a pas encore d'offres : le générateur retombe
    alors sur le seul lexique, sans erreur.
    """
    wanted, covered_tokens = _wanted(terms)
    if not wanted:
        return []

    rows = load_rows(profile_dir)
    if len(rows) < MIN_DOCUMENTS:
        return []

    # Les intitulés d'abord : une description parle souvent du métier voisin
    # (« permis B » dans une annonce de maçon) et noierait le corpus. La
    # description ne sert de secours que si les intitulés sont trop rares.
    in_title: list[dict[str, str]] = []
    in_text: list[dict[str, str]] = []
    others: list[dict[str, str]] = []
    for row in rows:
        title = normalize_text(row.get("title"))
        text = f"{title} {normalize_text(row.get('description'))}"
        if any(term in title for term in wanted):
            in_title.append(row)
        elif any(term in text for term in wanted):
            in_text.append(row)
        else:
            others.append(row)

    if len(in_title) >= MIN_DOCUMENTS:
        matched = in_title
        others = in_text + others
    else:
        matched = in_title + in_text
    if len(matched) < MIN_DOCUMENTS:
        return []

    # L'analyse se fait sur un échantillon : inutile de relire 5000 annonces
    # pour proposer dix mots-clés, et l'interface doit répondre vite.
    matched = _sample(matched)
    others = _sample(others)

    excluded = _excluded_tokens(rows)
    title_sizes = tuple(range(1, MAX_NGRAM + 1))
    description_sizes = tuple(range(2, MAX_NGRAM + 1))

    scores: Counter[str] = Counter()
    documents: Counter[str] = Counter()
    companies: dict[str, Counter[str]] = {}

    for row in matched:
        title = row.get("title") or ""
        description = (row.get("description") or "")[:DESCRIPTION_CHARS]
        # Une entreprise s'écrit de plusieurs façons (« Veolia »,
        # « Veolia Eau ») : seul le premier mot identifie le recruteur.
        company = normalize_text(row.get("company")).split()
        company = company[0] if company else ""
        weighted = [
            (phrase, TITLE_WEIGHT) for phrase in set(_phrases(title, title_sizes))
        ] + [(phrase, 1) for phrase in set(_phrases(description, description_sizes))]
        for phrase, weight in weighted:
            if excluded.intersection(phrase.split()):
                continue
            if _covered(phrase, covered_tokens):
                continue
            if not _informative(phrase, covered_tokens):
                continue
            scores[phrase] += weight
            documents[phrase] += 1
            if company:
                companies.setdefault(phrase, Counter())[company] += 1

    # Vocabulaire de syndicats de recrutement : présent partout, donc inutile.
    total = len(matched)
    candidates = [
        phrase
        for phrase, count in documents.items()
        if count >= MIN_REPEAT
        and count / total <= MAX_BOILERPLATE
        and not _one_company(companies.get(phrase), count)
    ]

    # Les meilleurs candidats d'abord : on n'en garde qu'une poignée à la fin.
    candidates.sort(key=lambda phrase: (-scores[phrase], -len(phrase), phrase))
    candidates = candidates[:MAX_SPECIFIC_CANDIDATES]

    # Spécificité : le métier doit en parler plus que les autres offres.
    if len(others) >= MIN_DOCUMENTS:
        other_counts: Counter[str] = Counter()
        for row in others:
            text = " " + normalize_text(
                f"{row.get('title') or ''} {(row.get('description') or '')[:DESCRIPTION_CHARS]}"
            ) + " "
            for phrase in candidates:
                if f" {phrase} " in text:
                    other_counts[phrase] += 1
        candidates = [
            phrase
            for phrase in candidates
            if documents[phrase] / total
            >= MIN_SPECIFICITY * other_counts[phrase] / len(others)
        ]

    kept: list[str] = []
    for phrase in candidates:
        if any(lexicon.contains_phrase(phrase, accepted) for accepted in kept):
            continue
        kept.append(phrase)
        if len(kept) >= limit:
            break
    return kept


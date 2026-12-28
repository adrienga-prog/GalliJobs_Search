"""lexicon.py — lexique métier embarqué (zéro configuration).

Option B du générateur de mots-clés : aucun réglage, aucun modèle à
télécharger, aucun appel réseau. Le lexique `lexique/metiers_fr.json`
décrit une soixantaine de familles de métiers (transport, bâtiment,
propreté, informatique, santé…) ; chaque famille fournit :

    - `termes`      : déclencheurs (intitulés de poste ou mots du métier) ;
    - `titre`       : mots-clés d'intitulé (bonus fort au scoring) ;
    - `description` : outils, permis, certifications, conditions d'exercice ;
    - `voisins`     : métiers proches, proposés à part (à cocher si l'on veut
                      élargir la recherche sans sortir du domaine).

Une famille se déclenche quand un de ses termes apparaît, en entier, dans
les termes de recherche du profil. Deux garde-fous évitent le bruit :

    - **le déclencheur le plus long gagne** : « conducteur de travaux »
      (3 mots) désactive la famille transport déclenchée par « conducteur » ;
    - les mots-clés déjà couverts par les termes saisis ne sont pas répétés.

Le lexique est complété, si elle existe, par une famille personnelle
`data/profiles/<profil>/lexique_perso.json` de même structure (facultatif).

Aucun mot-clé interdit ni malus n'est produit ici : ces listes restent à la
main de l'utilisateur.
"""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path

from dedup import normalize_text

logger = logging.getLogger(__name__)

# Fichier embarqué (livré avec le programme, jamais modifié par l'utilisateur).
LEXICON_PATH = Path(__file__).resolve().parent / "lexique" / "metiers_fr.json"

# Fichier personnel, facultatif, propre au profil actif.
PERSONAL_LEXICON_NAME = "lexique_perso.json"

# Plafonds : une liste de mots-clés reste lisible et filtrable à la main.
MAX_TITLE_KEYWORDS = 10
MAX_DESCRIPTION_KEYWORDS = 12
# Les métiers proches élargissent le filtre : quelques-uns suffisent, et
# l'interface les propose sans les retenir d'office.
MAX_NEIGHBOUR_KEYWORDS = 4

# Variantes de genre : à partir de cette longueur, et au plus ce nombre.
MIN_VARIANT_LENGTH = 4
MAX_VARIANTS_PER_WORD = 2

# Suffixes masculin → féminin (les termes sont normalisés, sans accents).
FEMININE_SUFFIXES = (
    ("teur", "trice"),
    ("eur", "euse"),
    ("ier", "iere"),
    ("ien", "ienne"),
    ("eux", "euse"),
    ("ant", "ante"),
    ("ent", "ente"),
    ("an", "ane"),
    ("on", "onne"),
    ("el", "elle"),
    ("et", "ette"),
    ("if", "ive"),
    ("er", "ere"),
)

# Suffixes féminin → masculin (pour comprendre « chauffeuse »).
MASCULINE_SUFFIXES = tuple(
    (feminine, masculine) for masculine, feminine in FEMININE_SUFFIXES
)


def _clean_list(values: object) -> list[str]:
    """Normalise une liste de mots-clés du lexique (doublons retirés)."""
    if not isinstance(values, list):
        return []
    cleaned: list[str] = []
    for value in values:
        keyword = " ".join(normalize_text(str(value)).split())
        if keyword and keyword not in cleaned:
            cleaned.append(keyword)
    return cleaned


def _read_families(path: Path) -> dict[str, dict[str, list[str]]]:
    """Lit un fichier de familles ; renvoie {} si absent ou illisible."""
    if not path.is_file():
        return {}
    try:
        # `utf-8-sig` : tolère un éventuel BOM (fichier retouché à la main).
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        logger.warning("Lexique ignoré (%s) : %s", path, error)
        return {}
    familles = raw.get("familles") if isinstance(raw, dict) else None
    if not isinstance(familles, dict):
        logger.warning("Lexique ignoré (%s) : clé « familles » absente.", path)
        return {}
    cleaned: dict[str, dict[str, list[str]]] = {}
    for key, family in familles.items():
        if not isinstance(family, dict):
            continue
        termes = _clean_list(family.get("termes"))
        if not termes:
            continue
        cleaned[str(key)] = {
            "termes": termes,
            "titre": _clean_list(family.get("titre")),
            "description": _clean_list(family.get("description")),
            "voisins": _clean_list(family.get("voisins")),
        }
    return cleaned


def load_families(profile_dir: Path | None = None) -> dict[str, dict[str, list[str]]]:
    """Familles embarquées, complétées par le lexique personnel du profil."""
    familles = _read_families(LEXICON_PATH)
    if profile_dir is None:
        import config  # import tardif : lexicon.py reste utilisable seul

        profile_dir = getattr(config, "PROFILE_DIR", None)
    if profile_dir:
        personal = _read_families(Path(profile_dir) / PERSONAL_LEXICON_NAME)
        for key, family in personal.items():
            existante = familles.get(key)
            if existante is None:
                familles[key] = family
                continue
            for name, values in family.items():
                merged = existante.setdefault(name, [])
                merged.extend(value for value in values if value not in merged)
    return familles


def token_match(left: str, right: str) -> bool:
    """Deux mots du même radical (« livreur » / « livreurs »)."""
    if left == right:
        return True
    short, long_ = sorted((left, right), key=len)
    return len(short) >= 5 and long_.startswith(short)


def contains_phrase(phrase: str, haystack: str) -> bool:
    """Vrai si la suite de mots `phrase` apparaît telle quelle dans `haystack`."""
    tokens = phrase.split()
    haystack_tokens = haystack.split()
    if not tokens or len(tokens) > len(haystack_tokens):
        return False
    for start in range(len(haystack_tokens) - len(tokens) + 1):
        window = haystack_tokens[start : start + len(tokens)]
        if all(
            token_match(word, other)
            for word, other in zip(tokens, window, strict=True)
        ):
            return True
    return False


def is_fragment(keyword: str, expressions: list[str]) -> bool:
    """Vrai si `keyword` n'est qu'un morceau d'une autre expression de la liste.

    Les mots doivent être identiques : « operateur » est un morceau de
    « operateur drone », mais « droniste » n'est pas un morceau de « drone ».
    """
    padded = f" {keyword} "
    return any(keyword != other and padded in f" {other} " for other in expressions)


# Articles définis, partitifs et contractés : ils ne comptent pas dans une
# expression, « pilote de drone » vaut « pilote drone ». Les textes sont
# normalisés (« d'opérateur » devient « d operateur »).
EXPRESSION_ARTICLES = frozenset(
    {"au", "aux", "d", "de", "des", "du", "l", "la", "le", "les"}
)


@lru_cache(maxsize=1024)
def expression_pattern(keyword: str) -> re.Pattern[str]:
    """Motif d'un mot-clé : expression complète, articles ignorés, pluriels tolérés.

    Les mots d'une expression doivent figurer dans l'ordre, en entier, chaque
    mot acceptant un « s » final. Entre deux mots, les articles définis,
    partitifs et contractés sont ignorés : « pilote de drone » correspond à
    « pilote drone » et à « pilotes de drones ». Un mot-clé d'un seul mot
    reste cherché comme mot entier (« 3d » trouve « 3ds » mais pas
    « 3DEXPERIENCE »).
    """
    words = keyword.split()
    if not words:
        return re.compile(r"(?!)")
    significant = (
        words
        if len(words) == 1
        else [word for word in words if word not in EXPRESSION_ARTICLES]
    )
    if not significant:
        # Expression faite uniquement d'articles : cherchée telle quelle.
        significant = words
    gap = r"\s+(?:(?:" + "|".join(sorted(EXPRESSION_ARTICLES)) + r")\s+)*"
    return re.compile(
        r"\b" + gap.join(re.escape(word) + r"s?" for word in significant) + r"\b"
    )


def variants(word: str) -> list[str]:
    """Variantes masculin/féminin d'un mot (« chauffeur » → « chauffeuse »)."""
    word = " ".join(normalize_text(word).split())
    if len(word) < MIN_VARIANT_LENGTH:
        return []
    found: list[str] = []
    for suffixes in (FEMININE_SUFFIXES, MASCULINE_SUFFIXES):
        for suffix, replacement in suffixes:
            if word.endswith(suffix) and len(word) > len(suffix):
                candidate = word[: -len(suffix)] + replacement
                if candidate != word and candidate not in found:
                    found.append(candidate)
                    break
    return found[:MAX_VARIANTS_PER_WORD]


def _term_haystack(terms: list[str]) -> str:
    """Termes normalisés, enrichis de leurs variantes de genre."""
    words: list[str] = []
    for term in terms:
        normalized = " ".join(normalize_text(str(term)).split())
        if not normalized:
            continue
        words.append(normalized)
        for word in normalized.split():
            words.extend(variants(word))
    return " ".join(words)


def matched_families(terms: list[str], profile_dir: Path | None = None) -> list[str]:
    """Clés des familles déclenchées, dans l'ordre du lexique.

    Quand deux familles se déclenchent, celle dont le déclencheur est le plus
    précis l'emporte : « conducteur de travaux » écarte la famille transport,
    déclenchée par le seul mot « conducteur ».
    """
    haystack = _term_haystack(terms)
    if not haystack:
        return []
    triggered: list[tuple[str, str]] = []
    for key, family in load_families(profile_dir).items():
        best = ""
        for trigger in family["termes"]:
            if len(trigger) > len(best) and contains_phrase(trigger, haystack):
                best = trigger
        if best:
            triggered.append((key, best))
    return [
        key
        for key, trigger in triggered
        if not any(
            trigger != other and contains_phrase(trigger, other) for _, other in triggered
        )
    ]


def suggestions(
    terms: list[str],
    profile_dir: Path | None = None,
    whole_expressions: bool = False,
) -> dict:
    """Mots-clés complémentaires tirés du lexique.

    Renvoie {"titre", "description", "voisins", "familles"}.
    Les mots-clés déjà présents dans les termes de recherche sont retirés :
    inutile de les recopier, le filtre les connaît déjà.

    Les métiers proches (`voisins`) sont renvoyés dans leur propre liste :
    ils élargissent le filtre, donc l'interface les propose sans les retenir
    d'office.

    `whole_expressions` : les variantes de genre d'une expression de plusieurs
    mots restent des expressions (« operateur drone » → « operatrice drone »)
    au lieu d'être ajoutées comme mots isolés.
    """
    haystack = _term_haystack(terms)
    familles = matched_families(terms, profile_dir)
    loaded = load_families(profile_dir)

    titre: list[str] = []
    description: list[str] = []
    voisins: list[str] = []

    def add(bucket: list[str], values: list[str]) -> None:
        for value in values:
            if value not in bucket and not contains_phrase(value, haystack):
                bucket.append(value)

    for key in familles:
        family = loaded[key]
        add(titre, family["titre"])
        add(description, family["description"])

    for key in familles:
        add(voisins, loaded[key]["voisins"])

    # Le féminin (ou le masculin) de chaque mot saisi : « chauffeur » et
    # « chauffeuse » ne se déduisent pas l'un de l'autre par sous-chaîne.
    for term in terms:
        words = normalize_text(str(term)).split()
        if whole_expressions and len(words) > 1:
            # Une expression reste entière : ses variantes de genre aussi.
            for index, word in enumerate(words):
                for variant in variants(word):
                    add(
                        titre,
                        [
                            " ".join(
                                [*words[:index], variant, *words[index + 1 :]]
                            )
                        ],
                    )
            continue
        for word in words:
            add(titre, variants(word))

    return {
        "titre": titre[:MAX_TITLE_KEYWORDS],
        "description": description[:MAX_DESCRIPTION_KEYWORDS],
        "voisins": [
            value
            for value in voisins
            if value not in titre and value not in description
        ][:MAX_NEIGHBOUR_KEYWORDS],
        "familles": familles,
    }

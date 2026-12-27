"""Tests des cartouches d'explication de la page Réglages.

Chaque bloc de texte de la page est un encadré fermable placé juste après le
titre de la carte : la croix le ferme, la pastille ⓘ le rouvre.

Lancer : python tests/test_settings_cartouches.py
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config

CART_TAG = '<aside class="cartouche"'


class SettingsCartouchesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        web = config.BASE_DIR / "web"
        cls.html = (web / "settings.html").read_text(encoding="utf-8")
        cls.app_js = (web / "app.js").read_text(encoding="utf-8")
        cls.css = (web / "style.css").read_text(encoding="utf-8")

    def cartouche_names(self) -> list[str]:
        tags = re.findall(r'<aside class="cartouche"[^>]*>', self.html)
        names = []
        for tag in tags:
            match = re.search(r'data-cartouche="([^"]+)"', tag)
            if match is None:
                self.fail(f"cartouche sans data-cartouche : {tag}")
            names.append(match.group(1))
        return names

    def test_every_cartouche_has_an_id_a_close_button_and_a_toggle(self) -> None:
        tags = re.findall(r'<aside class="cartouche"[^>]*>', self.html)
        self.assertGreaterEqual(len(tags), 6)
        names = self.cartouche_names()
        self.assertEqual(len(names), len(set(names)))
        for name in names:
            self.assertIn(f'id="cartouche-{name}"', self.html)
            self.assertIn(f'data-cartouche-toggle="{name}"', self.html)
            self.assertIn(f'aria-controls="cartouche-{name}"', self.html)
        self.assertEqual(self.html.count('class="cartouche-close"'), len(tags))
        self.assertEqual(self.html.count('class="cartouche-toggle"'), len(tags))
        # Chaque pastille de réouverture démarre masquée (cartouche ouvert).
        for tag in re.findall(r'<button[^>]*class="cartouche-toggle"[^>]*>', self.html):
            self.assertIn("hidden", tag)
        for tag in re.findall(r'<button[^>]*class="cartouche-close"[^>]*>', self.html):
            self.assertIn('type="button"', tag)
            self.assertIn('aria-label="Fermer', tag)

    def test_cartouche_sits_right_after_the_block_title(self) -> None:
        checked = 0
        for chunk in self.html.split("<section class="):
            if CART_TAG not in chunk:
                continue
            checked += 1
            title = chunk.index("<h2")
            cartouche = chunk.index(CART_TAG)
            self.assertLess(title, cartouche)
            between = chunk[title:cartouche]
            self.assertNotIn('class="grid', between)
            self.assertNotIn("<label", between)
            self.assertNotIn("<fieldset", between)
            self.assertNotIn('id="terms"', between)
        self.assertEqual(checked, len(self.cartouche_names()))

    def test_rewritten_block_texts(self) -> None:
        self.assertIn(
            "Entrez ici les mots-clés ou termes en lien avec votre travail.",
            self.html,
        )
        self.assertIn("Conseil : mettez-en le plus possible.", self.html)
        self.assertIn(
            "les mots-clés autorisés, eux, filtrent ensuite ces", self.html
        )
        self.assertIn("permis B, scooter", self.html)
        self.assertIn("taxi, Amazon, VTC", self.html)
        self.assertIn("Un mot-clé par ligne, au format", self.html)
        self.assertIn("Ingénieur réseau −50", self.html)
        self.assertIn('class="cartouche-warning"', self.html)

    def test_distance_hint_is_removed(self) -> None:
        self.assertNotIn("La distance max est calculée", self.html)
        self.assertNotIn("2 000 km couvre toute la France", self.html)
        self.assertNotIn("pour éliminer un maximum de bruit.", self.html)

    def test_static_explanations_are_no_longer_plain_hints(self) -> None:
        hints = re.findall(r'<p class="hint">\s*([^<]{0,60})', self.html)
        for text in hints:
            self.assertNotIn("Toutes les offres retenues partent sur Discord", text)
            self.assertNotIn("Le délai est une pause entre deux requêtes", text)
            self.assertNotIn("Supprimer ce registre signifie", text)

    def test_script_and_styles_wire_the_cartouches(self) -> None:
        self.assertIn('galliJobsClosedCartouches', self.app_js)
        self.assertIn("function initCartouches()", self.app_js)
        self.assertIn("initCartouches();", self.app_js)
        self.assertIn('".cartouche-close"', self.app_js)
        self.assertIn(".cartouche[hidden] { display: none; }", self.css)
        self.assertIn(".cartouche-close", self.css)
        self.assertIn(".cartouche-toggle[hidden] { display: none; }", self.css)


class OptionalCardMarkerTests(unittest.TestCase):
    """« (Facultatif) » en italique après le titre des blocs optionnels."""

    @classmethod
    def setUpClass(cls) -> None:
        web = config.BASE_DIR / "web"
        cls.html = (web / "settings.html").read_text(encoding="utf-8")
        cls.css = (web / "style.css").read_text(encoding="utf-8")

    def test_titles_carry_the_marker_instead_of_the_field_labels(self) -> None:
        self.assertEqual(self.html.count("(Facultatif)"), 2)
        self.assertIn(
            'Filtre de pertinence <em class="card-optional">(Facultatif)</em>',
            self.html,
        )
        self.assertIn(
            'Scoring <em class="card-optional">(Facultatif)</em>', self.html
        )
        # Plus de « (facultatif) » dans les libellés des champs.
        self.assertNotIn("(facultatif)", self.html)

    def test_marker_is_italic_and_muted(self) -> None:
        self.assertIn(".card-optional {", self.css)
        rule = self.css.split(".card-optional {", 1)[1].split("}", 1)[0]
        self.assertIn("font-style: italic;", rule)
        self.assertIn("color: var(--muted);", rule)


class CardActionsTests(unittest.TestCase):
    """Boutons de suppression : en haut à droite du bloc, libellés explicites."""

    @classmethod
    def setUpClass(cls) -> None:
        web = config.BASE_DIR / "web"
        cls.html = (web / "settings.html").read_text(encoding="utf-8")
        cls.app_js = (web / "app.js").read_text(encoding="utf-8")

    def _history_section(self) -> str:
        for chunk in self.html.split("<section class="):
            if "Historique" in chunk:
                return chunk
        self.fail("Bloc Historique introuvable.")

    def test_history_buttons_are_in_the_card_head(self) -> None:
        section = self._history_section()
        head = section.index('class="card-head"')
        button = section.index('id="reset-seen"')
        cartouche = section.index('<aside class="cartouche"')

        self.assertLess(head, button)
        self.assertLess(button, cartouche)
        # Les boutons ont été déplacés, pas dupliqués.
        self.assertEqual(self.html.count('id="reset-seen"'), 1)
        self.assertEqual(self.html.count('id="reset-seen-all"'), 1)

    def test_activity_buttons_use_explicit_labels(self) -> None:
        self.assertIn(">Supprimer (ce journal)</button>", self.html)
        self.assertIn(">Supprimer (tous les journaux)</button>", self.html)
        self.assertNotIn(">Effacer</button>", self.html)

    def test_activity_confirmations_use_supprimer(self) -> None:
        self.assertIn("Supprimer les journaux d'activité", self.app_js)
        self.assertIn("Supprimer le journal d'activité", self.app_js)
        self.assertNotIn("Effacer le journal d'activité", self.app_js)


class ScoringServerVersionGuardTests(unittest.TestCase):
    """L'interface prévient si le serveur n'a pas la séparation des malus.

    Un processus d'interface non relancé après la mise à jour renvoie encore
    l'ancienne clé `penalty_scores` : les blocs « Malus dans le titre » et
    « Malus dans la description » paraîtraient vides et l'enregistrement
    écraserait la saisie.
    """

    @classmethod
    def setUpClass(cls) -> None:
        web = config.BASE_DIR / "web"
        cls.app_js = (web / "app.js").read_text(encoding="utf-8")

    def test_fill_warns_when_the_server_lacks_split_penalties(self) -> None:
        fill = self.app_js.split("function fill(settings)", 1)[1]
        self.assertIn("scoringSettings.title_penalty_scores === undefined", fill)
        self.assertIn(
            "scoringSettings.description_penalty_scores === undefined", fill
        )
        self.assertIn("Le serveur tourne encore une ancienne version", fill)
        # L'avertissement est affiché avant que les blocs ne soient remplis.
        warning = fill.index("Le serveur tourne encore une ancienne version")
        self.assertLess(warning, fill.index('setScoreLines($("title-scores")'))

    def test_placeholders_show_the_penalty_format(self) -> None:
        html = (config.BASE_DIR / "web" / "settings.html").read_text(
            encoding="utf-8"
        )
        self.assertEqual(html.count('placeholder="mot-clé: -30"'), 2)
        self.assertEqual(html.count('placeholder="mot-clé: 30"'), 1)
        self.assertEqual(html.count('placeholder="mot-clé: 10"'), 1)


if __name__ == "__main__":
    unittest.main()

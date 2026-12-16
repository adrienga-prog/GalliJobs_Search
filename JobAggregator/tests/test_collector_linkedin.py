"""Tests de l'extraction des descriptions LinkedIn (sans réseau)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import collector

MARKUP_FRAGMENT = """
<div class="top-card-layout">
  <h2 class="top-card-layout__title">Employé de ménage</h2>
</div>
<section class="show-more-less-html">
  <h2>À propos de l'offre d'emploi</h2>
  <div class="show-more-less-html__markup show-more-less-html__markup--clamp-after-5">
    <p><strong>Missions</strong></p>
    <ul><li>Entretien des locaux</li><li>Repassage du linge</li></ul>
  </div>
</section>
"""

HEADING_FRAGMENT = """
<section class="description">
  <h3>À propos de l'offre d’emploi</h3>
  <div>Nous recherchons une personne rigoureuse pour l'entretien des
  bureaux et des parties communes, du lundi au vendredi.</div>
</section>
"""

JSON_LD_FRAGMENT = """
<script type="application/ld+json">
{"@context": "https://schema.org", "@type": "JobPosting",
 "title": "Agent de nettoyage",
 "description": "<p>Nettoyage de locaux industriels.</p>"}
</script>
"""


class LinkedinJobIdTests(unittest.TestCase):
    def test_job_id_from_url_variants(self) -> None:
        cases = {
            "https://www.linkedin.com/jobs/view/4501968909": "4501968909",
            "https://fr.linkedin.com/jobs/view/4501968909/": "4501968909",
            "https://www.linkedin.com/jobs/view/agent-de-menage-4501968909": "4501968909",
            "https://www.linkedin.com/jobs/view/4501968909?refId=abc&trackingId=1": "4501968909",
            "https://www.linkedin.com/jobs/search?currentJobId=4500805303&keywords=menage": "4500805303",
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(collector._linkedin_job_id(url), expected)

    def test_job_id_absent(self) -> None:
        self.assertEqual(collector._linkedin_job_id("https://www.linkedin.com/jobs/"), "")
        self.assertEqual(collector._linkedin_job_id(""), "")


class LinkedinDescriptionHtmlTests(unittest.TestCase):
    def test_markup_div(self) -> None:
        html = collector._linkedin_description_html(MARKUP_FRAGMENT)
        self.assertIn("Entretien des locaux", html)
        self.assertIn("Repassage du linge", html)
        self.assertNotIn("show-more-less-html__markup", html)

    def test_heading_fallback(self) -> None:
        html = collector._linkedin_description_html(HEADING_FRAGMENT)
        self.assertIn("entretien des", html)

    def test_json_ld_fallback(self) -> None:
        html = collector._linkedin_description_html(JSON_LD_FRAGMENT)
        self.assertIn("Nettoyage de locaux industriels", html)

    def test_json_ld_preferred_over_page_chrome(self) -> None:
        fragment = """
        <section class="core-section-container">
          <a>Back to the jobs page</a>
          <h2>À propos de l'offre d'emploi</h2>
          <div>Back to the jobs page Return Offer published on 05/10/2026 …</div>
        </section>
        """ + JSON_LD_FRAGMENT
        html = collector._linkedin_description_html(fragment)
        self.assertIn("Nettoyage de locaux industriels", html)
        self.assertNotIn("Back to the jobs page", html)

    def test_nothing_found(self) -> None:
        self.assertEqual(
            collector._linkedin_description_html("<html><body><p>vide</p></body></html>"),
            "",
        )


class LinkedinFormatTests(unittest.TestCase):
    def test_format_markdown_keeps_text(self) -> None:
        description = collector._format_description(
            collector._linkedin_description_html(MARKUP_FRAGMENT)
        )
        self.assertIn("Entretien des locaux", description)
        self.assertIn("Repassage du linge", description)
        for line in description.splitlines():
            self.assertEqual(line, line.rstrip())
        self.assertNotIn("\n\n\n", description)

    def test_format_empty(self) -> None:
        self.assertEqual(collector._format_description(""), "")
        self.assertEqual(collector._format_description("   "), "")


if __name__ == "__main__":
    unittest.main()

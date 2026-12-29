"""Tests de l'extraction des descriptions LinkedIn (sans réseau)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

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


class LinkedinCriteriaTests(unittest.TestCase):
    """Critères de la fiche invitée : type d'emploi, niveau, secteur."""

    CRITERIA_FRAGMENT = """
    <ul class="description__job-criteria-list">
      <li class="description__job-criteria-item">
        <h3 class="description__job-criteria-subheader">Niveau hiérarchique</h3>
        <span class="description__job-criteria-text">Premier emploi</span>
      </li>
      <li class="description__job-criteria-item">
        <h3 class="description__job-criteria-subheader">Type d’emploi</h3>
        <span class="description__job-criteria-text">Stage / Alternance</span>
      </li>
      <li class="description__job-criteria-item">
        <h3 class="description__job-criteria-subheader">Secteurs</h3>
        <span class="description__job-criteria-text">Jeux vidéo</span>
      </li>
    </ul>
    """

    CRITERIA_EN_FRAGMENT = """
    <li class="description__job-criteria-item">
      <h3>Employment type</h3>
      <span>Full-time</span>
    </li>
    """

    def test_criteria_are_parsed(self) -> None:
        criteria = collector._linkedin_criteria(self.CRITERIA_FRAGMENT)
        self.assertEqual(len(criteria), 3)
        self.assertEqual(
            next(value for label, value in criteria.items() if "emploi" in label),
            "Stage / Alternance",
        )
        self.assertEqual(criteria["niveau hierarchique"], "Premier emploi")

    def test_job_type_from_criteria(self) -> None:
        self.assertEqual(
            collector._linkedin_job_type(
                collector._linkedin_criteria(self.CRITERIA_FRAGMENT)
            ),
            "internship, alternance",
        )
        cases = {
            "Temps plein": "fulltime",
            "Temps partiel": "parttime",
            "Contrat / Freelance": "freelance, contract",
            "Intérim": "temporary",
            "Stage": "internship",
            "Alternance": "alternance",
            "Volontariat": "volunteer",
        }
        for label, expected in cases.items():
            with self.subTest(label=label):
                self.assertEqual(
                    collector._linkedin_job_type({"type d emploi": label}), expected
                )

    def test_combined_labels_keep_every_contract(self) -> None:
        """LinkedIn regroupe deux contrats dans un seul libellé."""
        self.assertEqual(
            collector._linkedin_employment_types("Stage / Alternance"),
            "internship, alternance",
        )
        self.assertEqual(
            collector._linkedin_employment_types("Contrat / Freelance"),
            "freelance, contract",
        )
        self.assertIsNone(collector._linkedin_employment_types(""))

    def test_job_type_accepts_english_criteria(self) -> None:
        self.assertEqual(
            collector._linkedin_job_type(
                collector._linkedin_criteria(self.CRITERIA_EN_FRAGMENT)
            ),
            "fulltime",
        )

    def test_job_type_absent(self) -> None:
        self.assertIsNone(collector._linkedin_job_type({}))
        self.assertIsNone(
            collector._linkedin_job_type({"type d emploi": "Autre"})
        )


class LinkedinFieldsTests(unittest.TestCase):
    """Complétion d'une offre LinkedIn avec ce que la fiche révèle."""

    def make_frame(self) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "site": "linkedin",
                    "job_url": "https://www.linkedin.com/jobs/view/4506899823",
                    "title": "3D Character Artist – Manga & Stylisé (H/F)",
                    "job_type": None,
                    "work_from_home_type": None,
                    "min_amount": float("nan"),
                    "max_amount": float("nan"),
                    "currency": None,
                    "interval": None,
                    "salary_source": None,
                    "description": None,
                }
            ]
        )

    def test_empty_fields_are_filled(self) -> None:
        jobs = self.make_frame()
        fields = {
            "description": (
                "Ce stage est non rémunéré (0 €). Il s'agit d'un stage "
                "conventionné de 8 semaines, intégralement en télétravail. "
                "Salaire : 2 200 € brut mensuel."
            ),
            "job_type": "internship",
        }
        collector._fill_linkedin_fields(jobs, 0, fields)

        self.assertEqual(jobs.at[0, "job_type"], "internship")
        self.assertEqual(jobs.at[0, "work_from_home_type"], "Remote")
        self.assertEqual(jobs.at[0, "min_amount"], 2200.0)
        self.assertEqual(jobs.at[0, "currency"], "EUR")
        self.assertEqual(jobs.at[0, "interval"], "monthly")
        self.assertEqual(jobs.at[0, "salary_source"], "linkedin")

    def test_existing_values_are_kept(self) -> None:
        jobs = self.make_frame()
        jobs.at[0, "job_type"] = "fulltime"
        jobs.at[0, "work_from_home_type"] = "Hybride"
        jobs.at[0, "min_amount"] = 30000.0
        fields = {
            "description": "Poste en 100% télétravail, 1 800 € par mois.",
            "job_type": "internship",
        }
        collector._fill_linkedin_fields(jobs, 0, fields)

        self.assertEqual(jobs.at[0, "job_type"], "fulltime")
        self.assertEqual(jobs.at[0, "work_from_home_type"], "Hybride")
        self.assertEqual(jobs.at[0, "min_amount"], 30000.0)
        self.assertIsNone(jobs.at[0, "salary_source"])

    def test_enrichment_uses_fetched_fields(self) -> None:
        jobs = self.make_frame()
        details = (
            {
                "description": "Stage de 6 mois, intégralement en télétravail.",
                "job_type": "internship",
            },
            False,
        )
        with mock.patch.object(
            collector, "_fetch_linkedin_details", return_value=details
        ), mock.patch.object(collector.time, "sleep", return_value=None):
            result = collector.enrich_missing_descriptions(jobs)

        self.assertIn("Stage de 6 mois", result.at[0, "description"])
        self.assertEqual(result.at[0, "job_type"], "internship")
        self.assertEqual(result.at[0, "work_from_home_type"], "Remote")


if __name__ == "__main__":
    unittest.main()

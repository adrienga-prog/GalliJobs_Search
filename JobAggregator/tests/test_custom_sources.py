"""Tests unitaires des adaptateurs de sources (sans réseau).

Lancer : python tests/test_custom_sources.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bs4 import BeautifulSoup
import requests

import config
import custom_sources as sources
import geo_filter


class CustomSourceHelpersTests(unittest.TestCase):
    def test_contract_mapping(self) -> None:
        self.assertEqual(sources._contract_job_type("CDI"), "fulltime")
        self.assertEqual(sources._contract_job_type("CDD 2 ans renouvelable"), "contract")
        self.assertEqual(sources._contract_job_type("Stage 3 à 6 mois"), "internship")
        self.assertEqual(sources._contract_job_type("Freelance"), "contract")
        self.assertEqual(sources._contract_job_type("Alternance"), "contract")
        self.assertEqual(sources._contract_job_type("Temps partiel"), "parttime")
        self.assertEqual(sources._contract_job_type("Intérim"), "temporary")
        self.assertIsNone(sources._contract_job_type(""))

    def test_remote_detection(self) -> None:
        self.assertEqual(sources._remote_from_text("100% télétravail"), (True, "Remote"))
        self.assertEqual(sources._remote_from_text("Télétravail partiel"), (False, "Hybride"))
        self.assertEqual(sources._remote_from_text("Présentiel"), (None, None))
        self.assertEqual(
            sources._remote_from_text("stage intégralement en télétravail"),
            (True, "Remote"),
        )

    def test_salary_from_text_requires_an_explicit_period(self) -> None:
        self.assertEqual(
            sources.salary_from_text("Salaire : 2 200 € brut mensuel."),
            (2200.0, None, "EUR", "monthly"),
        )
        self.assertEqual(
            sources.salary_from_text("Rémunération 35 000 € / an"),
            (35000.0, None, "EUR", "yearly"),
        )
        self.assertEqual(
            sources.salary_from_text("12 € de l'heure"),
            (12.0, None, "EUR", "hourly"),
        )
        self.assertEqual(
            sources.salary_from_text("Entre 2 000 et 2 500 € par mois"),
            (2000.0, 2500.0, "EUR", "monthly"),
        )
        # Un montant isolé peut être une prime ou un budget : rien n'est déduit.
        self.assertEqual(
            sources.salary_from_text("Ce stage est non rémunéré (0 €)."),
            (None, None, None, None),
        )
        self.assertEqual(sources.salary_from_text(""), (None, None, None, None))
        self.assertEqual(sources.salary_from_text(None), (None, None, None, None))

    def test_search_term_matching(self) -> None:
        self.assertTrue(
            sources._matches_search_term(
                "Environment Technical Artist", "Environment Artist"
            )
        )
        self.assertTrue(
            sources._matches_search_term("Graphiste 3D", "Graphiste 3D")
        )
        self.assertFalse(
            sources._matches_search_term("Concepteur 3D", "3D Artist")
        )
        self.assertFalse(
            sources._matches_search_term("3DEXPERIENCE", "3D")
        )
        self.assertTrue(
            sources._matches_search_term("Environment Artists", "Environment Artist")
        )

    def test_city_clean_for_apec(self) -> None:
        self.assertEqual(geo_filter.clean_city("Lille - 59"), "Lille")
        self.assertEqual(geo_filter.clean_city("Paris 17 - 75"), "Paris 17")

    def test_parse_dates(self) -> None:
        self.assertEqual(sources._parse_iso_date("2026-12-14T10:00:00Z"), date(2026, 12, 14))
        self.assertEqual(sources._parse_french_date("14/12/26"), date(2026, 12, 14))
        self.assertIsNone(sources._parse_french_date("date invalide"))

    def test_parse_int_accepts_api_codes(self) -> None:
        """Codes APEC : entier, chaîne numérique entière, sinon None."""
        self.assertEqual(sources._parse_int(101888), 101888)
        self.assertEqual(sources._parse_int(" 101888 "), 101888)
        self.assertEqual(sources._parse_int(20949.0), 20949)
        self.assertIsNone(sources._parse_int(None))
        self.assertIsNone(sources._parse_int(""))
        self.assertIsNone(sources._parse_int("inconnu"))
        self.assertIsNone(sources._parse_int(True))
        self.assertIsNone(sources._parse_int(12.5))
        self.assertIsNone(sources._parse_int({}))

    def test_attr_str_normalises_soup_attributes(self) -> None:
        """Un attribut HTML peut être None, une chaîne ou une liste."""
        self.assertEqual(sources._attr_str(None), "")
        self.assertEqual(sources._attr_str("  /annonce/1.html "), "/annonce/1.html")
        self.assertEqual(sources._attr_str(["/annonce/1.html"]), "/annonce/1.html")
        self.assertEqual(sources._attr_str(["/annonce/1.html", "/annonce/2.html"]), "/annonce/1.html")
        self.assertEqual(sources._attr_str([]), "")


class WttjMappingTests(unittest.TestCase):
    def test_row(self) -> None:
        hit = {
            "name": "3D Artist",
            "slug": "3d-artist_paris_ABC",
            "reference": "ref-1",
            "published_at": "2026-12-14T10:00:00Z",
            "contract_type": "full_time",
            "remote": "fulltime",
            "offices": [
                {
                    "city": "Paris",
                    "local_state": "Île-de-France",
                    "country": "France",
                    "country_code": "FR",
                }
            ],
            "organization": {
                "name": "Studio Test",
                "slug": "studio-test",
                "logo": {"url": "https://example.com/logo.png"},
            },
            "summary": "Un poste 3D.",
            "profile": "Blender et 3ds Max.",
            "key_missions": ["Modéliser", "Texturer"],
            "salary_yearly_minimum": 40000,
            "salary_maximum": 50000,
            "salary_currency": "EUR",
            "salary_period": "yearly",
        }
        row = sources._wttj_row(hit)

        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row["site"], "wttj")
        self.assertEqual(row["job_type"], "fulltime")
        self.assertEqual(row["is_remote"], True)
        self.assertEqual(row["work_from_home_type"], "Remote")
        self.assertEqual(row["date_posted"], date(2026, 12, 14))
        self.assertEqual(row["location"], "Paris, Île-de-France, France")
        self.assertEqual(row["min_amount"], 40000)
        self.assertIn("Blender", row["description"])
        self.assertEqual(
            row["job_url"],
            "https://www.welcometothejungle.com/fr/companies/studio-test/jobs/3d-artist_paris_ABC",
        )

    def test_remote_mapping(self) -> None:
        self.assertEqual(sources._wttj_remote("fulltime"), (True, "Remote"))
        self.assertEqual(sources._wttj_remote("partial"), (False, "Hybride"))
        self.assertEqual(sources._wttj_remote("punctual"), (False, "Hybride"))
        self.assertEqual(sources._wttj_remote("no"), (False, "Non"))
        self.assertEqual(sources._wttj_remote("unknown"), (None, None))


class ProfilCultureMappingTests(unittest.TestCase):
    def test_card(self) -> None:
        html = """
        <a class="link_offre" href="/annonce/graphiste-3d-123.html">
          <article>
            <div class="heading"><h6>Graphiste 3D</h6></div>
            <div class="entity"><small>Studio Culture</small><small>Paris 10e</small></div>
            <div class="about">
              <div>
                <span>Art • Architecture • Design</span>
                <span>CDI</span>
                <span>Dès que possible</span>
              </div>
              <div><span>14/12/26</span></div>
            </div>
          </article>
        </a>
        """
        soup = BeautifulSoup(html, "html.parser")
        link_tag = soup.select_one("a.link_offre")
        self.assertIsNotNone(link_tag)
        assert link_tag is not None
        card = sources._pc_card(link_tag)

        self.assertIsNotNone(card)
        assert card is not None
        self.assertEqual(card["title"], "Graphiste 3D")
        self.assertEqual(card["company"], "Studio Culture")
        self.assertEqual(card["location"], "Paris 10e")
        self.assertEqual(card["contract"], "CDI")
        self.assertEqual(card["posted"], date(2026, 12, 14))
        self.assertEqual(
            card["url"],
            "https://www.profilculture.com/annonce/graphiste-3d-123.html",
        )

    def test_card_url_accepts_multi_valued_href(self) -> None:
        html = """
        <a class="link_offre">
          <article>
            <div class="heading"><h6>Graphiste 3D</h6></div>
            <div class="entity"><small>Studio Culture</small><small>Paris 10e</small></div>
          </article>
        </a>
        """
        soup = BeautifulSoup(html, "html.parser")
        link_tag = soup.select_one("a.link_offre")
        self.assertIsNotNone(link_tag)
        assert link_tag is not None
        # Les stubs bs4 réservent les listes à AttributeValueList ; à
        # l'exécution, un href multi-valué est une simple liste de chaînes.
        link_tag["href"] = [  # type: ignore[arg-type]
            "/annonce/graphiste-3d-123.html",
            "/annonce/autre.html",
        ]

        card = sources._pc_card(link_tag)

        self.assertIsNotNone(card)
        assert card is not None
        self.assertEqual(
            card["url"],
            "https://www.profilculture.com/annonce/graphiste-3d-123.html",
        )


class AfjvMappingTests(unittest.TestCase):
    def test_rss_fallbacks(self) -> None:
        item = {
            "title": "3D Artist",
            "link": "https://emploi.afjv.com/emploi-jeux-video/EINF1-1",
            "description": "Studio Test recrute un(e) 3D Artist. Poste basé à Paris (75)",
            "published": date(2026, 12, 14),
            "categories": ["CDI", "France", "Infographie"],
        }
        row = sources._afjv_row(item, fetch_descriptions=False)

        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row["company"], "Studio Test")
        self.assertEqual(row["location"], "Paris (75)")
        self.assertEqual(row["job_type"], "fulltime")
        self.assertEqual(row["date_posted"], date(2026, 12, 14))

    def test_rss_company_and_location(self) -> None:
        text = "Nostra Games recrute un(e) Game Artist. Poste basé à Meudon (92)"
        self.assertEqual(sources._afjv_rss_company(text), "Nostra Games")
        self.assertEqual(sources._afjv_rss_location(text), "Meudon (92)")

    def test_list_items_build_absolute_links(self) -> None:
        timestamp = int(datetime.now(timezone.utc).timestamp())
        html = f"""
        <section data-ref="1">
          <a class="emp_pos" href="/emploi-jeux-video/EINF1-1">3D Artist</a>
          <span class="empt_soc">Studio Test</span>
          <span class="emp_vil">Paris (75)</span>
          <span class="emp_cat">CDI</span>
          <span class="emp_dat" data-ts="{timestamp}"></span>
        </section>
        <section data-ref="2">
          <a class="emp_pos">Offre sans lien</a>
        </section>
        """
        response = mock.Mock(text=html)
        response.raise_for_status.return_value = None
        with mock.patch.object(sources, "_request", return_value=response), \
                mock.patch.object(sources, "_AFJV_LIST_CACHE", None):
            items = sources._afjv_list_items()

        self.assertEqual(len(items), 1)
        self.assertEqual(
            items[0]["link"],
            "https://emploi.afjv.com/emploi-jeux-video/EINF1-1",
        )
        self.assertEqual(items[0]["title"], "3D Artist")
        # La source convertit l'horodatage en date UTC : comparer à la même
        # conversion, sinon le test casse entre minuit local et minuit UTC.
        self.assertEqual(
            items[0]["published"],
            datetime.fromtimestamp(timestamp, timezone.utc).date(),
        )


class ApecMappingTests(unittest.TestCase):
    def test_row(self) -> None:
        offre = {
            "id": "179407255",
            "numeroOffre": "179407255W",
            "intitule": "3D Artist F/H",
            "nomCommercial": "Studio APEC",
            "lieuTexte": "Lille - 59",
            "texteOffre": "Modélisation 3D et rendu.",
            "datePublication": "2026-12-14T11:46:18.000+0000",
            "typeContrat": 101888,
            "idNomTeletravail": 20949,
        }
        row = sources._apec_row(offre)

        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row["job_type"], "fulltime")
        self.assertEqual(row["location"], "Lille - 59")
        self.assertEqual(geo_filter.clean_city(row["location"]), "Lille")
        self.assertEqual(row["date_posted"], date(2026, 12, 14))
        self.assertIn("/179407255W", row["job_url"])

    def test_remote_code_is_hybrid(self) -> None:
        row = sources._apec_row(
            {
                "numeroOffre": "1W",
                "intitule": "3D Artist",
                "lieuTexte": "Paris - 75",
                "typeContrat": "101888",
                "idNomTeletravail": "12345",
            }
        )
        self.assertIsNotNone(row)
        assert row is not None
        self.assertIsNone(row["is_remote"])
        self.assertEqual(row["work_from_home_type"], "Hybride")
        self.assertEqual(row["job_type"], "fulltime")


class ApecCredentialsTests(unittest.TestCase):
    """Résolution du cookie APEC et comportement en cas de blocage DataDome."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cookie_file = Path(self._tmp.name) / "apec_cookie.txt"
        self.patches = [
            mock.patch.object(config, "APEC_COOKIE_FILE", self.cookie_file),
            mock.patch.object(config, "APEC_COOKIE", ""),
            mock.patch.object(config, "APEC_USER_AGENT", ""),
            mock.patch.object(config, "APEC_USE_BROWSER", False),
            mock.patch.dict(
                os.environ,
                {"APEC_COOKIE": "", "APEC_USER_AGENT": "", "APEC_USE_BROWSER": ""},
            ),
        ]
        for patch in self.patches:
            patch.start()
        sources._APEC_DISABLED = False

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        sources._APEC_DISABLED = False
        self._tmp.cleanup()

    def test_environment_wins_over_file_and_config(self) -> None:
        self.cookie_file.write_text("datadome=fichier\n", encoding="utf-8")
        config.APEC_COOKIE = "datadome=config"
        os.environ["APEC_COOKIE"] = "datadome=env; mogobiz_uuid=1"
        os.environ["APEC_USER_AGENT"] = "UA-Env"

        cookie, user_agent = sources._apec_credentials()

        self.assertEqual(cookie, "datadome=env; mogobiz_uuid=1")
        self.assertEqual(user_agent, "UA-Env")

    def test_profile_file_accepts_copied_headers(self) -> None:
        self.cookie_file.write_text(
            "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) Test\n"
            "Cookie: datadome=abc123; mogobiz_uuid=xyz\n",
            encoding="utf-8",
        )

        cookie, user_agent = sources._apec_credentials()

        self.assertEqual(cookie, "datadome=abc123; mogobiz_uuid=xyz")
        self.assertIn("Mozilla/5.0", user_agent)

    def test_cookie_prefix_is_stripped(self) -> None:
        self.cookie_file.write_text("Cookie: datadome=abc\n", encoding="utf-8")

        cookie, _ = sources._apec_credentials()

        self.assertEqual(cookie, "datadome=abc")

    def test_config_fallback_and_empty(self) -> None:
        self.assertEqual(sources._apec_credentials(), ("", ""))

        config.APEC_COOKIE = " datadome=depuis-config "

        self.assertEqual(
            sources._apec_credentials(), ("datadome=depuis-config", "")
        )

    def test_session_applies_cookie_and_user_agent(self) -> None:
        session = sources._apec_session(
            "datadome=abc123; mogobiz_uuid=xyz", "UA-Test"
        )

        self.assertEqual(session.headers["User-Agent"], "UA-Test")
        self.assertEqual(session.cookies.get("datadome"), "abc123")
        self.assertEqual(session.cookies.get("mogobiz_uuid"), "xyz")

    def test_403_disables_source_for_the_run(self) -> None:
        class FakeResponse:
            status_code = 403
            headers = {"x-datadome": "protected"}
            text = "https://geo.captcha-delivery.com/captcha/"

        class FakeSession:
            def get(self, *args, **kwargs):  # noqa: ANN002, ANN003
                return FakeResponse()

            def post(self, *args, **kwargs):  # noqa: ANN002, ANN003
                return FakeResponse()

        with mock.patch.object(
            sources, "_apec_session", lambda *a, **k: FakeSession()
        ):
            with self.assertLogs("custom_sources", level="WARNING") as captured:
                frame = sources._collect_apec("3D Artist", 5, True)

        self.assertTrue(frame.empty)
        self.assertTrue(sources._APEC_DISABLED)
        self.assertIn("DataDome", "\n".join(captured.output))


class JoobleMappingTests(unittest.TestCase):
    """Conversion des cartes Jooble vers le format commun."""

    def test_search_url_uses_term_and_reference_city(self) -> None:
        self.assertEqual(
            sources._jooble_url("femme de ménage"),
            "https://fr.jooble.org/emploi-femme-de-m%C3%A9nage/"
            + quote(config.REFERENCE_CITY, safe=""),
        )

    def test_card_is_mapped(self) -> None:
        card = {
            "id": "123456",
            "href": (
                "https://fr.jooble.org/jdp/123456"
                "?jobAge=50&ckey=femme+menage"
            ),
            "title": "Aide ménagère H/F",
            "company": "Azaé Marignane",
            "location": "Carry-le-Rouet, Bouches-du-Rhône",
            "date_text": "il y a 2 jours",
            "salary": "15,3 € à 16,5 €/heure",
            "snippet": "Entretien du domicile et accompagnement.",
            "tags": ["CDI", "Temps partiel"],
        }
        row = sources._jooble_row(card)

        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row["site"], "jooble")
        self.assertEqual(row["id"], "123456")
        self.assertEqual(row["title"], "Aide ménagère H/F")
        self.assertEqual(row["company"], "Azaé Marignane")
        self.assertEqual(row["job_type"], "fulltime")
        self.assertEqual(row["salary_source"], "jooble")
        self.assertIn("Entretien", row["description"])
        self.assertEqual(
            row["date_posted"],
            (datetime.now(timezone.utc) - timedelta(hours=50)).date(),
        )

    def test_relative_date_without_job_age(self) -> None:
        card = {"href": "", "date_text": "il y a 3 jours"}
        self.assertEqual(
            sources._parse_jooble_date(card),
            (datetime.now(timezone.utc) - timedelta(days=3)).date(),
        )

    def test_card_without_title_or_link_is_ignored(self) -> None:
        self.assertIsNone(sources._jooble_row({"title": "", "href": ""}))


class ArtStationMappingTests(unittest.TestCase):
    def test_row(self) -> None:
        job = {
            "hash_id": "NyaD",
            "title": "3D Artist",
            "description": "<p>Modélisation 3D.</p>",
            "about": "<p>Studio test.</p>",
            "skills": "Blender",
            "apply_link": "https://example.com/apply",
            "company_name": "Studio Test",
            "company_url": "https://example.com",
            "work_remotely": True,
            "job_type": "permanent",
            "created_at": "2026-12-14T10:00:00+00:00",
            "recruitment_company": {
                "name": "Studio Test",
                "logo_thumb_url": "https://example.com/logo.png",
            },
            "salary_range": {
                "min_salary": 40000,
                "max_salary": 50000,
                "currency": "EUR",
                "period": "year",
            },
            "recruitment_localities": [
                {"locality": {"formatted_name": "Paris, France"}}
            ],
        }
        row = sources._artstation_row(job)

        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row["site"], "artstation")
        self.assertEqual(row["job_url"], "https://www.artstation.com/jobs/NyaD")
        self.assertEqual(row["job_url_direct"], "https://example.com/apply")
        self.assertEqual(row["company"], "Studio Test")
        self.assertEqual(row["location"], "Paris, France")
        self.assertEqual(row["job_type"], "fulltime")
        self.assertEqual(row["date_posted"], date(2026, 12, 14))
        self.assertEqual(row["interval"], "yearly")
        self.assertEqual(row["min_amount"], 40000)
        self.assertTrue(row["is_remote"])
        self.assertIn("Modélisation 3D", row["description"])
        self.assertIn("Compétences : Blender", row["description"])

    def test_collect_uses_query_and_pages(self) -> None:
        response = mock.Mock(status_code=200)
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "total_count": 1,
            "data": [
                {
                    "hash_id": "abc",
                    "title": "Environment Artist",
                    "created_at": date.today().isoformat(),
                    "job_type": "contract",
                }
            ],
        }
        with mock.patch.object(sources, "_request", return_value=response) as request:
            frame = sources._collect_artstation("Environment Artist", 30, True)

        self.assertEqual(len(frame), 1)
        self.assertEqual(frame.iloc[0]["site"], "artstation")
        self.assertEqual(request.call_args.kwargs["params"]["query"], "Environment Artist")


class ApecBrowserTests(unittest.TestCase):
    """Le mode navigateur réel est prioritaire sur le mode HTTP/cookie."""

    def setUp(self) -> None:
        sources._APEC_DISABLED = False

    def tearDown(self) -> None:
        sources._APEC_DISABLED = False

    def test_environment_can_disable_browser_mode(self) -> None:
        with mock.patch.dict(os.environ, {"APEC_USE_BROWSER": "0"}):
            self.assertFalse(sources._apec_browser_enabled())
        with mock.patch.dict(os.environ, {"APEC_USE_BROWSER": "1"}):
            self.assertTrue(sources._apec_browser_enabled())
        with mock.patch.dict(os.environ, {"APEC_USE_BROWSER": ""}):
            with mock.patch.object(config, "APEC_USE_BROWSER", True):
                self.assertTrue(sources._apec_browser_enabled())

    def test_collect_uses_browser_result_without_http(self) -> None:
        offre = {
            "id": "179407255",
            "numeroOffre": "179407255W",
            "intitule": "3D Artist F/H",
            "nomCommercial": "Studio APEC",
            "lieuTexte": "Lille - 59",
            "texteOffre": "Modélisation 3D et rendu.",
            "datePublication": date.today().isoformat(),
            "typeContrat": 101888,
            "idNomTeletravail": 20949,
        }
        with mock.patch.object(
            sources, "_apec_browser_enabled", return_value=True
        ), mock.patch.object(
            sources,
            "_apec_browser_search",
            return_value={"resultats": [offre]},
        ) as browser_search, mock.patch.object(
            sources, "_apec_session"
        ) as http_session:
            frame = sources._collect_apec("3D Artist", 5, True)

        self.assertEqual(len(frame), 1)
        self.assertEqual(frame.iloc[0]["site"], "apec")
        browser_search.assert_called_once()
        http_session.assert_not_called()


class BrowserSilentModeTests(unittest.TestCase):
    """Fenêtre Edge silencieuse : hors écran, sans passer en headless."""

    def test_silent_mode_can_be_overridden_by_environment(self) -> None:
        with mock.patch.dict(os.environ, {"APEC_BROWSER_SILENT": ""}), \
                mock.patch.object(config, "APEC_BROWSER_SILENT", True):
            self.assertTrue(sources._browser_silent_mode("APEC"))
        with mock.patch.dict(os.environ, {"APEC_BROWSER_SILENT": "0"}), \
                mock.patch.object(config, "APEC_BROWSER_SILENT", True):
            self.assertFalse(sources._browser_silent_mode("APEC"))
        with mock.patch.dict(os.environ, {"JOOBLE_BROWSER_SILENT": "1"}), \
                mock.patch.object(config, "JOOBLE_BROWSER_SILENT", False):
            self.assertTrue(sources._browser_silent_mode("JOOBLE"))

    def test_offscreen_arguments_keep_a_real_browser(self) -> None:
        args = sources._browser_launch_args(headless=False, silent=True)

        self.assertIn("--window-position=-32000,-32000", args)
        self.assertIn("--window-size=1280,900", args)
        self.assertIn("--disable-backgrounding-occluded-windows", args)
        self.assertIn("--disable-background-timer-throttling", args)
        self.assertIn("--disable-blink-features=AutomationControlled", args)
        self.assertFalse(any(arg.startswith("--headless") for arg in args))

    def test_offscreen_arguments_are_skipped_when_headless_or_visible(self) -> None:
        for headless, silent in ((True, True), (False, False)):
            args = sources._browser_launch_args(headless=headless, silent=silent)
            self.assertFalse(
                any(arg.startswith("--window-position") for arg in args)
            )
            self.assertFalse(any(arg.startswith("--window-size") for arg in args))
            self.assertIn("--disable-blink-features=AutomationControlled", args)

    def test_window_is_moved_with_cdp(self) -> None:
        session = mock.Mock()
        session.send.side_effect = [{"windowId": 7}, {}, {}]
        context = mock.Mock()
        context.new_cdp_session.return_value = session

        sources._move_browser_window_offscreen(context, object())

        self.assertEqual(
            session.send.call_args_list[0].args, ("Browser.getWindowForTarget",)
        )
        state_call, bounds_call = session.send.call_args_list[1:]
        self.assertEqual(state_call.args[0], "Browser.setWindowBounds")
        self.assertEqual(state_call.args[1]["bounds"], {"windowState": "normal"})
        bounds = bounds_call.args[1]["bounds"]
        self.assertEqual(bounds["left"], -32000)
        self.assertEqual(bounds["top"], -32000)
        self.assertEqual(bounds["width"], 1280)
        self.assertEqual(bounds["height"], 900)
        session.detach.assert_called_once()

    def test_window_move_failure_is_not_fatal(self) -> None:
        context = mock.Mock()
        context.new_cdp_session.side_effect = RuntimeError("cdp indisponible")
        sources._move_browser_window_offscreen(context, object())

        session = mock.Mock()
        session.send.side_effect = RuntimeError("échec CDP")
        context = mock.Mock()
        context.new_cdp_session.return_value = session
        sources._move_browser_window_offscreen(context, object())
        session.detach.assert_called_once()


class BrowserWindowHidingTests(unittest.TestCase):
    """La fenêtre d'Edge (APEC, Jooble) est masquée, pas seulement déplacée."""

    def test_masked_window_keeps_the_renderer_awake(self) -> None:
        args = sources._browser_launch_args(headless=False, silent=True)

        self.assertIn("--start-minimized", args)
        self.assertIn("--disable-features=CalculateNativeWinOcclusion", args)

    def test_hiding_helpers_are_inert_outside_windows(self) -> None:
        with mock.patch.object(sources.sys, "platform", "linux"):
            self.assertEqual(sources._browser_profile_pids(Path("profil")), [])
            self.assertEqual(sources._hide_windows_for_pids({1}), 0)
            self.assertFalse(sources._hide_browser_window(Path("profil")))

    def test_both_sources_hide_the_window_before_the_offscreen_fallback(self) -> None:
        script = (
            Path(__file__).resolve().parents[1] / "custom_sources.py"
        ).read_text(encoding="utf-8")

        # Le masquage Win32 puis le repli hors écran sont dans le lancement
        # commun ; APEC et Jooble passent tous deux par lui.
        self.assertEqual(script.count("= _launch_persistent_browser("), 2)
        self.assertEqual(script.count("not _hide_browser_window(profile"), 1)
        self.assertEqual(
            script.count("_move_browser_window_offscreen(context, page)"), 1
        )
        # CDP n'existe pas sous Firefox : le repli hors écran le concerne pas.
        self.assertIn('if choice.engine == "chromium":', script)
        self.assertIn(", fenêtre masquée", script)

    def test_firefox_receives_no_chromium_flags(self) -> None:
        self.assertEqual(sources._browser_launch_args(False, True, "firefox"), [])
        self.assertTrue(sources._browser_launch_args(False, True, "chromium"))

    def test_channel_preference_reads_the_environment_first(self) -> None:
        with mock.patch.dict(sources.os.environ, {"APEC_BROWSER_CHANNEL": "opera"}):
            self.assertEqual(sources._browser_channel_preference("APEC"), "opera")
        with mock.patch.dict(sources.os.environ, {}, clear=True):
            self.assertEqual(sources._browser_channel_preference("APEC"), "auto")


class BrowserLaunchRetryTests(unittest.TestCase):
    """Un Edge resté ouvert sur le profil ne fait pas perdre la source."""

    def setUp(self) -> None:
        self._apec_state = dict(sources._APEC_BROWSER_STATE)
        self._jooble_state = dict(sources._JOOBLE_BROWSER_STATE)
        self._apec_flags = (
            sources._APEC_BROWSER_WARNED,
            sources._APEC_BROWSER_UNAVAILABLE,
            sources._APEC_BROWSER_RETRIED,
        )
        self._jooble_flags = (
            sources._JOOBLE_BROWSER_WARNED,
            sources._JOOBLE_BROWSER_UNAVAILABLE,
            sources._JOOBLE_BROWSER_RETRIED,
        )

    def tearDown(self) -> None:
        sources._APEC_BROWSER_STATE.clear()
        sources._APEC_BROWSER_STATE.update(self._apec_state)
        sources._JOOBLE_BROWSER_STATE.clear()
        sources._JOOBLE_BROWSER_STATE.update(self._jooble_state)
        (
            sources._APEC_BROWSER_WARNED,
            sources._APEC_BROWSER_UNAVAILABLE,
            sources._APEC_BROWSER_RETRIED,
        ) = self._apec_flags
        (
            sources._JOOBLE_BROWSER_WARNED,
            sources._JOOBLE_BROWSER_UNAVAILABLE,
            sources._JOOBLE_BROWSER_RETRIED,
        ) = self._jooble_flags

    @staticmethod
    def _playwright_failing_once(context: mock.Mock) -> mock.Mock:
        chromium = mock.Mock()
        chromium.launch_persistent_context.side_effect = [
            RuntimeError("Target page, context or browser has been closed"),
            context,
        ]
        return mock.Mock(chromium=chromium)

    @staticmethod
    def _single_choice() -> object:
        """Un seul navigateur candidat : le repli ne masque pas le retry."""
        return sources.browser_choice.BrowserChoice(
            key="msedge",
            label="Microsoft Edge",
            engine="chromium",
            channel="msedge",
            executable=None,
            process_name="msedge.exe",
        )

    def test_apec_launch_is_retried_after_closing_stray_browsers(self) -> None:
        page = mock.Mock()
        context = mock.Mock()
        context.pages = [page]
        playwright = self._playwright_failing_once(context)
        sources._APEC_BROWSER_WARNED = False
        sources._APEC_BROWSER_UNAVAILABLE = False
        sources._APEC_BROWSER_RETRIED = False
        with (
            mock.patch.object(
                sources, "_shared_playwright", return_value=playwright
            ),
            mock.patch.object(sources, "_browser_silent_mode", return_value=False),
            mock.patch.object(
                sources.browser_choice,
                "available",
                return_value=[self._single_choice()],
            ),
            mock.patch.object(sources, "_close_profile_browsers") as close,
            mock.patch.object(sources.time, "sleep", return_value=None),
            mock.patch.object(config, "APEC_BROWSER_HEADLESS", True),
        ):
            result = sources._apec_browser_start_locked()

        self.assertIs(result, page)
        self.assertEqual(playwright.chromium.launch_persistent_context.call_count, 2)
        close.assert_called_once()

    def test_jooble_launch_is_retried_after_closing_stray_browsers(self) -> None:
        page = mock.Mock()
        context = mock.Mock()
        context.pages = [page]
        playwright = self._playwright_failing_once(context)
        sources._JOOBLE_BROWSER_WARNED = False
        sources._JOOBLE_BROWSER_UNAVAILABLE = False
        sources._JOOBLE_BROWSER_RETRIED = False
        with (
            mock.patch.object(
                sources, "_shared_playwright", return_value=playwright
            ),
            mock.patch.object(sources, "_browser_silent_mode", return_value=False),
            mock.patch.object(
                sources.browser_choice,
                "available",
                return_value=[self._single_choice()],
            ),
            mock.patch.object(sources, "_close_profile_browsers") as close,
            mock.patch.object(sources.time, "sleep", return_value=None),
            mock.patch.object(config, "JOOBLE_BROWSER_HEADLESS", True),
        ):
            result = sources._jooble_browser_start_locked()

        self.assertIs(result, page)
        self.assertEqual(playwright.chromium.launch_persistent_context.call_count, 2)
        close.assert_called_once()


class ArtStationRetryTests(unittest.TestCase):
    """Une erreur réseau passagère sur l'API ArtStation est réessayée."""

    @mock.patch.object(sources.time, "sleep", return_value=None)
    def test_request_is_retried_once(self, _sleep: mock.Mock) -> None:
        response = mock.Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"data": [], "total_count": 0}
        with (
            mock.patch.object(
                sources,
                "_request",
                side_effect=[
                    requests.ConnectionError("DNS"),
                    response,
                ],
            ) as request,
            mock.patch.object(sources.logger, "warning") as warning,
        ):
            frame = sources._collect_artstation("Archviz", 10, True)

        self.assertEqual(request.call_count, 2)
        warning.assert_not_called()
        self.assertTrue(frame.empty)


if __name__ == "__main__":
    unittest.main()


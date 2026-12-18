"""Tests du verrou MAC du backoffice (accès réservé à une machine).

Lancer : python tests/test_webapp_admin_access.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import ui_theme
import webapp

# Adresses fictives, sous la forme normalisée (12 chiffres hexadécimaux).
ALLOWED = "001122334455"
FOREIGN = "AABBCCDDEEFF"


class MacParsingTests(unittest.TestCase):
    def test_normalize_mac_accepts_every_usual_notation(self) -> None:
        for value in (
            "00-11-22-33-44-55",
            "00:11:22:33:44:55",
            "001122334455",
            "  00-11-22-33-44-55  ",
        ):
            with self.subTest(value=value):
                self.assertEqual(webapp._normalize_mac(value), ALLOWED)

    def test_normalize_mac_rejects_incomplete_or_foreign_text(self) -> None:
        for value in (
            "",
            "dynamique",
            "00-11-22",
            "ZZ-00-11-22-33-44",
            "00 11 22",
        ):
            with self.subTest(value=value):
                self.assertEqual(webapp._normalize_mac(value), "")

    def test_parse_arp_table_reads_unicast_ipv4_entries(self) -> None:
        output = (
            "Interface : 172.26.242.4 --- 0xd\r\n"
            "  Adresse Internet      Adresse physique      Type\r\n"
            "  172.26.242.119        00-11-22-33-44-55     dynamique\r\n"
            "  172.26.242.120        aa-bb-cc-dd-ee-ff     dynamique\r\n"
            "  172.26.242.255        ff-ff-ff-ff-ff-ff     statique\r\n"
            "  224.0.0.22            01-00-5e-00-00-16     statique\r\n"
        )

        table = webapp._parse_arp_table(output)

        self.assertEqual(table["172.26.242.119"], ALLOWED)
        self.assertEqual(table["172.26.242.120"], FOREIGN)
        self.assertEqual(table["172.26.242.255"], "FFFFFFFFFFFF")
        self.assertNotIn("Interface", table)


class ClientMacResolutionTests(unittest.TestCase):
    """Boucle locale et clients distants ne sont pas résolus de la même façon."""

    def setUp(self) -> None:
        webapp._MAC_CACHE.clear()
        self.addCleanup(webapp._MAC_CACHE.clear)

    def test_loopback_uses_local_nic_addresses_and_cache(self) -> None:
        with mock.patch.object(
            webapp, "_local_macs", return_value={ALLOWED, FOREIGN}
        ) as local:
            self.assertEqual(webapp._client_macs("127.0.0.1"), {ALLOWED, FOREIGN})
            self.assertEqual(webapp._client_macs("127.0.0.1"), {ALLOWED, FOREIGN})

        local.assert_called_once_with()

    def test_remote_client_is_resolved_through_arp(self) -> None:
        with mock.patch.object(webapp, "_remote_mac", return_value=FOREIGN) as remote:
            self.assertEqual(webapp._client_macs("192.168.1.10"), {FOREIGN})

        remote.assert_called_once_with("192.168.1.10")

    def test_unresolved_client_keeps_no_mac_and_is_not_cached(self) -> None:
        with mock.patch.object(webapp, "_remote_mac", return_value=""):
            self.assertEqual(webapp._client_macs("192.168.1.50"), set())

        self.assertNotIn("192.168.1.50", webapp._MAC_CACHE)

    def test_backoffice_allowed_compares_the_authorized_mac(self) -> None:
        with mock.patch.object(webapp, "backoffice_mac", return_value=ALLOWED):
            with mock.patch.object(
                webapp, "_client_macs", return_value={ALLOWED, FOREIGN}
            ):
                self.assertTrue(webapp.backoffice_allowed("127.0.0.1"))

            with mock.patch.object(webapp, "_client_macs", return_value={FOREIGN}):
                self.assertFalse(webapp.backoffice_allowed("127.0.0.1"))

    def test_backoffice_is_disabled_without_configured_mac(self) -> None:
        with mock.patch.object(webapp, "backoffice_mac", return_value=""):
            self.assertFalse(webapp.backoffice_allowed("127.0.0.1"))


class BackofficeHttpTests(unittest.TestCase):
    """Le vrai handler HTTP applique le verrou sur les routes du backoffice."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.object(config, "DATA_DIR", Path(self._tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

        # Verrou MAC activé pour ces tests : la valeur est locale, jamais
        # versionnée (variable d'environnement ou data/backoffice_mac.txt).
        mac_env = mock.patch.dict(
            os.environ, {webapp.BACKOFFICE_MAC_ENV: "00-11-22-33-44-55"}
        )
        mac_env.start()
        self.addCleanup(mac_env.stop)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), webapp.SettingsHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        host, port = self.server.server_address[:2]
        self.base_url = f"http://{host}:{port}"

    def get(self, path: str) -> tuple[int, str]:
        try:
            with urllib.request.urlopen(
                f"{self.base_url}{path}", timeout=5
            ) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def post(self, path: str, payload: dict) -> tuple[int, str]:
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def test_backoffice_is_disabled_without_configured_mac(self) -> None:
        with mock.patch.dict(os.environ) as env:
            env.pop(webapp.BACKOFFICE_MAC_ENV, None)
            status, _body = self.get("/admin")
            self.assertEqual(status, 403)
            status, body = self.get("/")
            self.assertNotIn("backoffice-link", body)

    def test_admin_is_served_to_the_authorized_mac(self) -> None:
        with mock.patch.object(webapp, "_client_macs", return_value={ALLOWED}):
            for path in webapp.BACKOFFICE_PATHS:
                with self.subTest(path=path):
                    status, _body = self.get(path)
                    self.assertEqual(status, 200)

    def test_admin_is_refused_from_another_mac(self) -> None:
        with mock.patch.object(webapp, "_client_macs", return_value={FOREIGN}):
            for path in webapp.BACKOFFICE_PATHS:
                with self.subTest(path=path):
                    status, body = self.get(path)
                    self.assertEqual(status, 403)
                    self.assertIn("Backoffice", body)

    def test_theme_writes_are_refused_from_another_mac(self) -> None:
        with mock.patch.object(webapp, "_client_macs", return_value={FOREIGN}):
            status, _body = self.post("/api/ui", {"colors": {"--bg": "#101010"}})
            self.assertEqual(status, 403)
            status, _body = self.post("/api/ui/reset", {})
            self.assertEqual(status, 403)

        # Rien n'a été enregistré : le thème reste vide.
        self.assertFalse(ui_theme.load()["colors"])
        self.assertFalse(ui_theme.theme_path().exists())

    def test_theme_writes_are_accepted_from_the_authorized_mac(self) -> None:
        with mock.patch.object(webapp, "_client_macs", return_value={ALLOWED}):
            status, body = self.post("/api/ui", {"colors": {"--bg": "#101010"}})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["colors"], {"--bg": "#101010"})

            status, body = self.post("/api/ui/reset", {})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["colors"], {})

    def test_settings_page_stays_open_from_another_mac(self) -> None:
        with mock.patch.object(webapp, "_client_macs", return_value={FOREIGN}):
            status, body = self.get("/api/ui")
            self.assertEqual(status, 200)
            self.assertIn("colors", json.loads(body))

            status, _body = self.get("/app.js")
            self.assertEqual(status, 200)

    def test_backoffice_button_is_hidden_from_another_mac(self) -> None:
        with mock.patch.object(webapp, "_client_macs", return_value={FOREIGN}):
            status, body = self.get("/")

        self.assertEqual(status, 200)
        self.assertNotIn("backoffice-link", body)
        self.assertNotIn('href="/admin"', body)

    def test_backoffice_button_is_shown_to_the_authorized_mac(self) -> None:
        with mock.patch.object(webapp, "_client_macs", return_value={ALLOWED}):
            status, body = self.get("/")

        self.assertEqual(status, 200)
        self.assertIn('id="backoffice-link"', body)
        self.assertIn('href="/admin"', body)


if __name__ == "__main__":
    unittest.main()

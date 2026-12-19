"""Tests de l'emplacement des scripts d'installation (installer/ et racine).

Lancer : python tests/test_installer_layout.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLER_DIR = REPO_ROOT / "installer"
INSTALLER = INSTALLER_DIR / "GalliJobs_Search_INSTALL.ps1"


class InstallerLayoutTests(unittest.TestCase):
    """Les scripts PowerShell vivent dans installer/, les .bat restent a la racine."""

    def test_scripts_live_in_the_installer_folder(self) -> None:
        for name in (
            "GalliJobs_Search_INSTALL.ps1",
            "GalliJobs_Search_UNINSTALL.ps1",
        ):
            self.assertTrue((INSTALLER_DIR / name).is_file(), name)
            self.assertFalse((REPO_ROOT / name).exists(), name)

    def test_root_batch_files_keep_a_fallback_to_the_root_script(self) -> None:
        """Une installation existante garde ses scripts a la racine."""
        for name, script in (
            ("GalliJobs_Search_INSTALL.bat", "GalliJobs_Search_INSTALL.ps1"),
            ("GalliJobs_Search_UNINSTALL.bat", "GalliJobs_Search_UNINSTALL.ps1"),
        ):
            content = (REPO_ROOT / name).read_text(encoding="utf-8")

            self.assertIn(f"installer\\{script}", content)
            self.assertIn('if not exist "%PS1%"', content)
            self.assertIn(script, content)

    def test_installer_copies_the_scripts_to_the_installation_root(self) -> None:
        content = (INSTALLER_DIR / "GalliJobs_Search_INSTALL.ps1").read_text(
            encoding="utf-8"
        )

        for relative in (
            "installer\\GalliJobs_Search_INSTALL.ps1",
            "installer\\GalliJobs_Search_UNINSTALL.ps1",
        ):
            self.assertIn(relative, content)
        # La source est dans installer/, la destination reste la racine.
        self.assertIn("Split-Path -Leaf $relative", content)
        # Le projet peut aussi etre dans le dossier parent du script.
        self.assertIn('Join-Path $script:Root "JobAggregator\\main.py"', content)

    def test_uninstaller_finds_the_installer_next_to_it(self) -> None:
        content = (INSTALLER_DIR / "GalliJobs_Search_UNINSTALL.ps1").read_text(
            encoding="utf-8"
        )

        self.assertIn(
            '$installer = Join-Path $scriptDir "GalliJobs_Search_INSTALL.ps1"',
            content,
        )
        self.assertIn('Join-Path $root "JobAggregator\\main.py"', content)

    def test_zip_install_is_removed_completely(self) -> None:
        """Sans .git, la desinstallation supprime le dossier entier."""
        installer = (INSTALLER_DIR / "GalliJobs_Search_INSTALL.ps1").read_text(
            encoding="utf-8"
        )
        self.assertIn("$isGitCheckout", installer)
        self.assertIn('Join-Path $Dir ".git"', installer)
        self.assertIn(
            "$removeFolder = (-not $inPlace) -or $RemoveSource -or "
            "(-not $isGitCheckout)",
            installer,
        )
        # Les dossiers generes partent aussi quand le code est conserve.
        self.assertIn('"logdev_temp"', installer)
        self.assertIn("Dossier partiellement supprime", installer)

        wrapper = (INSTALLER_DIR / "GalliJobs_Search_UNINSTALL.ps1").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            '$isGitCheckout = Test-Path -LiteralPath '
            '(Join-Path $installDir ".git")',
            wrapper,
        )
        self.assertIn("$inPlace -and -not $isGitCheckout", wrapper)

    def test_shortcuts_are_removed_everywhere(self) -> None:
        """Bureau utilisateur, Bureau public, menus et barre des taches."""
        installer = (INSTALLER_DIR / "GalliJobs_Search_INSTALL.ps1").read_text(
            encoding="utf-8"
        )
        for location in (
            'GetFolderPath("Desktop")',
            'GetFolderPath("CommonDesktopDirectory")',
            'GetFolderPath("Programs")',
            'GetFolderPath("CommonPrograms")',
            "User Pinned",
        ):
            self.assertIn(location, installer)
        self.assertIn('"GalliJobs*.lnk"', installer)
        self.assertIn('"Desinstaller GalliJobs*.lnk"', installer)
        # Le bilan ne ment pas : ce qui reste est signale.
        self.assertIn("Raccourci restant", installer)


class InstallerBrowserTests(unittest.TestCase):
    """Etape facultative : installer Chromium si aucun navigateur n'existe.

    APEC (DataDome) et Jooble (Cloudflare) ont besoin d'un vrai navigateur ;
    l'installateur en detecte un, sinon propose le Chromium de Playwright.
    """

    def setUp(self) -> None:
        self.content = INSTALLER.read_text(encoding="utf-8")

    def test_step_runs_after_the_dependencies(self) -> None:
        self.assertIn("function Get-CompatibleBrowser {", self.content)
        self.assertIn("function Install-Browser {", self.content)
        self.assertIn("Install-Browser $Dir", self.content)
        self.assertLess(
            self.content.index('Write-Ok "Dependances installees et verifiees."'),
            self.content.index("Install-Browser $Dir"),
        )

    def test_known_browsers_and_playwright_builds_are_detected(self) -> None:
        for needle in ("msedge.exe", "chrome.exe", "opera.exe"):
            self.assertIn(needle, self.content)
        self.assertIn("ms-playwright", self.content)
        self.assertIn("chromium-*", self.content)
        self.assertIn("firefox-*", self.content)

    def test_chromium_is_installed_through_playwright(self) -> None:
        self.assertIn("-m playwright install chromium", self.content)

    def test_step_stays_optional(self) -> None:
        # Question par defaut Oui, et switches pour les installations pilotees.
        self.assertIn("[switch]$NoBrowser", self.content)
        self.assertIn("[switch]$InstallBrowser", self.content)
        self.assertIn("Read-YesNo $question $true", self.content)
        self.assertIn("$script:Silent -and -not $InstallBrowser", self.content)
        # Echec du telechargement : avertissement, pas d'installation bloquee.
        self.assertIn("Installation de Chromium impossible", self.content)

    def test_script_stays_ascii(self) -> None:
        raw = INSTALLER.read_bytes()

        self.assertEqual([value for value in raw if value > 127], [])

    def test_script_parses_without_error(self) -> None:
        powershell = shutil.which("powershell") or shutil.which("pwsh")
        if not powershell:
            self.skipTest("PowerShell indisponible")
        target = str(INSTALLER).replace("'", "''")
        command = (
            "$e = $null; $t = $null; "
            "[void][System.Management.Automation.Language.Parser]::ParseFile("
            f"'{target}', [ref]$t, [ref]$e); $e.Count"
        )
        result = subprocess.run(
            [powershell, "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=120,
        )

        self.assertEqual(result.stdout.strip(), "0", result.stderr)


if __name__ == "__main__":
    unittest.main()

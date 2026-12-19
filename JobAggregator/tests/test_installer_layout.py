"""Tests de l'emplacement des scripts d'installation (installer/ et racine).

Lancer : python tests/test_installer_layout.py
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLER_DIR = REPO_ROOT / "installer"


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


if __name__ == "__main__":
    unittest.main()

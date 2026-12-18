# GalliJobs Search - desinstallation complete.
# ASCII uniquement : Windows PowerShell 5.1 lit ce fichier sans probleme.
# Supprime le programme, les raccourcis, les taches planifiees et toutes les
# donnees (profils, historiques, webhook Discord, cookies). Aucune sauvegarde.

[CmdletBinding()]
param(
    [switch]$Force,
    [switch]$NoPause,
    [switch]$RemoveSource
)

$ErrorActionPreference = "Stop"
$scriptDir = $PSScriptRoot
# Dans le depot source, les scripts vivent dans installer/ : le projet est dans
# le dossier parent. Dans une installation, les deux scripts sont a la racine.
$root = $scriptDir
if (-not (Test-Path -LiteralPath (Join-Path $root "JobAggregator\main.py"))) {
    $parent = Split-Path -Parent $root
    if ($parent -and (Test-Path -LiteralPath (Join-Path $parent "JobAggregator\main.py"))) {
        $root = $parent
    }
}
$installer = Join-Path $scriptDir "GalliJobs_Search_INSTALL.ps1"

Write-Host ""
Write-Host ("=" * 72) -ForegroundColor Red
Write-Host "  GalliJobs Search - desinstallation complete" -ForegroundColor Red
Write-Host ("=" * 72) -ForegroundColor Red
Write-Host ""
Write-Host "  Cette operation supprime definitivement :" -ForegroundColor Yellow
Write-Host "    - le programme et son environnement Python"
Write-Host "    - les raccourcis (Bureau et menu Demarrer)"
Write-Host "    - les taches planifiees et le demarrage automatique"
Write-Host "    - les profils, historiques, webhooks Discord et cookies"
Write-Host ""
Write-Host "  Aucune sauvegarde des donnees ne sera faite." -ForegroundColor Yellow
Write-Host "  Si le programme est installe dans son dossier source, le code" -ForegroundColor Yellow
Write-Host "  source est conserve par defaut (une question vous sera posee)." -ForegroundColor Yellow
Write-Host ""

if (-not $Force) {
    $answer = Read-Host "Tout supprimer ? Tapez O pour confirmer [o/N]"
    if ([string]::IsNullOrWhiteSpace($answer) -or $answer.Trim() -notmatch '^(o|oui|y|yes)$') {
        Write-Host "Desinstallation annulee." -ForegroundColor Green
        if (-not $NoPause) { [void](Read-Host "Appuyez sur Entree pour fermer") }
        exit 0
    }
}

if (-not (Test-Path -LiteralPath $installer)) {
    Write-Host ("Installateur introuvable : " + $installer) -ForegroundColor Red
    Write-Host "Supprimez le dossier d'installation manuellement." -ForegroundColor Yellow
    if (-not $NoPause) { [void](Read-Host "Appuyez sur Entree pour fermer") }
    exit 1
}

# Determine si l'installation est aussi le dossier source : dans ce cas, on
# demande une confirmation supplementaire avant de supprimer le code et .git.
$installDir = $root
try {
    $reg = Get-ItemProperty -Path "HKCU:\Software\GalliJobs Search" -ErrorAction Stop
    if ($reg.InstallDir) { $installDir = [string]$reg.InstallDir }
} catch { }
if (-not (Test-Path -LiteralPath (Join-Path $installDir "JobAggregator\main.py"))) {
    $installDir = $root
}
$sourceDir = $root
$markerPath = Join-Path $installDir ".galli_jobs_install.json"
if (Test-Path -LiteralPath $markerPath) {
    try {
        $marker = Get-Content -LiteralPath $markerPath -Raw | ConvertFrom-Json
        if ($marker.source_dir) { $sourceDir = [string]$marker.source_dir }
    } catch { }
}
$inPlace = (
    [IO.Path]::GetFullPath($installDir).TrimEnd('\') -eq
    [IO.Path]::GetFullPath($sourceDir).TrimEnd('\')
)
$removeSourceFlag = [bool]$RemoveSource
# Un dossier sans historique Git est une simple installation (archive ZIP) :
# il sera supprime entierement, sans question inutile.
$isGitCheckout = Test-Path -LiteralPath (Join-Path $installDir ".git")
if ($inPlace -and -not $isGitCheckout) {
    Write-Host ""
    Write-Host "Installation depuis une archive : le dossier sera supprime entierement." -ForegroundColor Green
    Write-Host ("  " + $installDir) -ForegroundColor Green
} elseif ($inPlace -and -not $removeSourceFlag -and -not $Force) {
    Write-Host ""
    Write-Host ("Le programme est installe dans son dossier source : " + $installDir) -ForegroundColor Yellow
    Write-Host "Supprimer aussi le code source et l'historique Git (.git) ?" -ForegroundColor Yellow
    $answer = Read-Host "Code source a supprimer ? [o/N]"
    if (-not [string]::IsNullOrWhiteSpace($answer) -and $answer.Trim() -match '^(o|oui|y|yes)$') {
        $removeSourceFlag = $true
    }
}

# Quitte le dossier d'installation : Windows ne peut pas supprimer un dossier
# qui est le repertoire courant d'un processus.
try {
    Set-Location -LiteralPath $env:TEMP
} catch {
    Set-Location -LiteralPath $env:SystemDrive
}

# -PurgeData supprime toutes les donnees sans sauvegarde dans Documents.
# -RemoveSource supprime aussi le dossier complet (code + .git) lorsque
# l'installation est un dossier source.
$installerArgs = @("-Action", "Uninstall", "-PurgeData", "-Silent", "-NoPause")
if ($removeSourceFlag) { $installerArgs += "-RemoveSource" }
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer @installerArgs
$code = $LASTEXITCODE
if ($null -eq $code) { $code = 0 }

Write-Host ""
if ($code -eq 0) {
    Write-Host "Desinstallation terminee." -ForegroundColor Green
} else {
    Write-Host ("La desinstallation a echoue (code " + $code + ").") -ForegroundColor Red
    Write-Host "Consultez les messages ci-dessus, puis reessayez." -ForegroundColor Yellow
}
if (-not $NoPause) { [void](Read-Host "Appuyez sur Entree pour fermer") }
exit $code

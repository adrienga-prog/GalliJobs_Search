# GalliJobs Search - compilation des lanceurs d'installation et de desinstallation.
# Genere a la racine du depot : GalliJobs_Search_INSTALL.exe et
# GalliJobs_Search_UNINSTALL.exe. Chaque executable porte l'icone du raccourci
# du Bureau correspondant (JobAggregator\Img\GalliJobs*.ico).
# ASCII uniquement : Windows PowerShell 5.1 lit ce fichier sans probleme.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$source = Join-Path $PSScriptRoot "launcher\GalliJobsLauncher.cs"
$images = Join-Path $root "JobAggregator\Img"

$csc = Join-Path $env:SystemRoot "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path -LiteralPath $csc)) {
    $csc = Join-Path $env:SystemRoot "Microsoft.NET\Framework\v4.0.30319\csc.exe"
}
if (-not (Test-Path -LiteralPath $csc)) {
    throw "csc.exe introuvable : .NET Framework 4 est requis pour compiler les lanceurs."
}
if (-not (Test-Path -LiteralPath $source)) {
    throw "Source introuvable : $source"
}

foreach ($target in @(
    @{ Name = "GalliJobs_Search_INSTALL"; Icon = "GalliJobs.ico" },
    @{ Name = "GalliJobs_Search_UNINSTALL"; Icon = "GalliJobs_Uninstall.ico" }
)) {
    $out = Join-Path $root ($target.Name + ".exe")
    $icon = Join-Path $images $target.Icon
    if (-not (Test-Path -LiteralPath $icon)) { throw "Icone introuvable : $icon" }
    & $csc /nologo /optimize+ /target:exe "/out:$out" "/win32icon:$icon" $source
    if ($LASTEXITCODE -ne 0) { throw "Compilation impossible : $out" }
    Write-Host ("   OK  " + (Split-Path -Leaf $out))
}

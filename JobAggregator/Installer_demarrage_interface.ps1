param(
    [switch]$Desinstaller,
    [switch]$WhatIf
)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$taskName = "GalliJobs Interface"

if ($Desinstaller) {
    if ($WhatIf) {
        Write-Host "Tache a supprimer si presente : $taskName"
        exit 0
    }
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Demarrage automatique supprime (tache : $taskName)."
    exit 0
}

$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path -LiteralPath $pythonw)) {
    $python = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $python) {
        Write-Host "Python est introuvable dans le PATH."
        exit 1
    }

    $pythonw = Join-Path (Split-Path -Parent $python) "pythonw.exe"
    if (-not (Test-Path -LiteralPath $pythonw)) {
        $pythonw = $python
        Write-Host "pythonw.exe introuvable : l'icone demarrera avec une fenetre de console."
    }
}

$script = Join-Path $root "tray_app.py"
if (-not (Test-Path -LiteralPath $script)) {
    Write-Host "Fichier introuvable : $script"
    exit 1
}
$argument = "`"$script`""

if ($WhatIf) {
    Write-Host "Tache a creer : $taskName"
    Write-Host "  Programme   : $pythonw"
    Write-Host "  Arguments   : $argument"
    Write-Host "  Declencheur : ouverture de session de $env:USERNAME"
    exit 0
}

$action = New-ScheduledTaskAction -Execute $pythonw -Argument $argument -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description "Icone GalliJobs Search (interface de reglages) dans la zone de notification." `
    -Force | Out-Null

Write-Host "Tache '$taskName' creee : l'icone demarrera a chaque ouverture de session."
Write-Host "Pour la supprimer : powershell -ExecutionPolicy Bypass -File .\Installer_demarrage_interface.ps1 -Desinstaller"

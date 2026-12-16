param(
    [int]$Heures = 0,
    [string[]]$Profils = @(),
    [switch]$Exclusif,
    [switch]$ResetChrono,
    [switch]$WhatIf
)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path

# PowerShell appelé avec -File reçoit « archviz,jeu-video » comme une seule
# chaîne : on la découpe pour accepter une liste séparée par des virgules
# (utilisé par le recalage après une collecte manuelle).
$Profils = @($Profils | ForEach-Object { $_ -split ',' } | Where-Object { $_ })

# Un profil est planifié quand son script Collecte_<profil>.bat existe. Sa
# fréquence vient de son settings.json (section schedule.interval_hours) ;
# -Heures force la même fréquence pour tous les profils. Il n'y a plus d'heure
# de départ : le profil démarre ~1 minute après le script ; si plusieurs
# profils sont programmés ensemble, ils sont décalés de 10 minutes les uns des
# autres (dans l'ordre alphabétique). Avec -ResetChrono, le premier lancement
# est « maintenant + fréquence » (remise à zéro après une collecte manuelle).
$allProfiles = @()
$profilesRoot = Join-Path $root "data\profiles"
if (Test-Path -LiteralPath $profilesRoot) {
    $offset = 0
    foreach ($dir in (Get-ChildItem -LiteralPath $profilesRoot -Directory | Sort-Object Name)) {
        if ($dir.Name.StartsWith(".")) { continue }
        $bat = "Collecte_" + $dir.Name + ".bat"
        if (-not (Test-Path -LiteralPath (Join-Path $root $bat))) { continue }

        # Un profil désactivé depuis l'interface ne doit plus être reprogrammé.
        $statePath = Join-Path $dir.FullName "profile_state.json"
        $enabled = $true
        if (Test-Path -LiteralPath $statePath) {
            try {
                $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
                if ($state -and $state.enabled -eq $false) { $enabled = $false }
            } catch {
                $enabled = $true
            }
        }
        if (-not $enabled) { continue }

        $hours = 0
        $settingsPath = Join-Path $dir.FullName "settings.json"
        if (Test-Path -LiteralPath $settingsPath) {
            try {
                $settings = Get-Content -LiteralPath $settingsPath -Raw | ConvertFrom-Json
                if ($settings.schedule -and $settings.schedule.interval_hours) {
                    $hours = [int]$settings.schedule.interval_hours
                }
            } catch {
                Write-Host "Frequence illisible pour $($dir.Name) : valeur par defaut utilisee."
            }
        }
        if ($hours -lt 1 -or $hours -gt 24) { $hours = 2 }
        if ($Heures -gt 0) { $hours = $Heures }

        $allProfiles += @{
            Name   = $dir.Name
            Bat    = $bat
            Offset = $offset
            Hours  = $hours
        }
        $offset += 10
    }
}

$profiles = $allProfiles
if ($Profils.Count -gt 0) {
    $profiles = $allProfiles | Where-Object { $Profils -contains $_.Name }
}

# Le décalage de 10 minutes ne doit s'appliquer qu'aux profils réellement
# sélectionnés. Sinon, appliquer « menage » seul héritait de l'offset de tous
# les profils (ex. 30 min) au lieu de démarrer ~1 min après l'application.
$offset = 0
foreach ($profile in $profiles) {
    $profile.Offset = $offset
    $offset += 10
}

# -ResetChrono : la prochaine exécution est fixée à « maintenant + fréquence
# du profil » (utilisé après une collecte manuelle : le compte à rebours repart
# de zéro). Sans ce commutateur, le premier lancement a lieu ~1 minute après
# l'application de la fréquence.
$baseTime = (Get-Date).AddMinutes(1)
if ($ResetChrono) { $baseTime = Get-Date }

$failed = $false
foreach ($profile in $profiles) {
    if ($ResetChrono) {
        $start = $baseTime.AddMinutes(($profile.Hours * 60) + $profile.Offset).ToString("HH:mm")
    } else {
        $start = $baseTime.AddMinutes($profile.Offset).ToString("HH:mm")
    }
    $minutes = $profile.Hours * 60
    $taskName = "GalliJobs Search - " + $profile.Name
    $oldTaskName = "JobSpy - " + $profile.Name
    $trigger = "toutes les $($profile.Hours) h, premier lancement $start"

    if ($WhatIf) {
        Write-Host "Ancienne tache a supprimer si presente : $oldTaskName"
        $command = "schtasks /Create /SC MINUTE /MO $minutes /TN `"$taskName`" /TR `"$root\$($profile.Bat)`" /ST $start /F"
        Write-Host $command
    } else {
        & schtasks /Delete /TN "$oldTaskName" /F 2>$null | Out-Null
        Write-Host "Creation de la tache : $taskName ($trigger)"
        & schtasks /Create /SC MINUTE /MO $minutes /TN "$taskName" /TR "`"$root\$($profile.Bat)`"" /ST $start /F
        if ($LASTEXITCODE -ne 0) {
            $failed = $true
        }
    }
}

# -Profils limite la création aux profils demandés ; les autres tâches ne
# sont supprimées que si -Exclusif est précisé (ancien comportement du CLI).
if ($Profils.Count -gt 0 -and $Exclusif) {
    $excluded = $allProfiles | Where-Object { $Profils -notcontains $_.Name }
    foreach ($profile in $excluded) {
        $names = @(
            "GalliJobs Search - " + $profile.Name,
            "JobSpy - " + $profile.Name
        )
        foreach ($name in $names) {
            if ($WhatIf) {
                Write-Host "Tache a supprimer si presente : $name"
            } else {
                & schtasks /Delete /TN "$name" /F 2>$null | Out-Null
            }
        }
    }
}

# Supprime les tâches des profils qui n'existent plus (profil renommé ou
# supprimé) : sans cela, elles continueraient à lancer un script disparu.
$known = @($allProfiles | ForEach-Object { "GalliJobs Search - " + $_.Name })
$existing = @()
try {
    $existing = @(Get-ScheduledTask -TaskName "GalliJobs Search - *" -ErrorAction SilentlyContinue)
} catch {
    $existing = @()
}
foreach ($task in $existing) {
    if ($known -contains $task.TaskName) { continue }
    if ($WhatIf) {
        Write-Host "Tache obsolete a supprimer : $($task.TaskName)"
    } else {
        try {
            Unregister-ScheduledTask -TaskName $task.TaskName -Confirm:$false -ErrorAction Stop
            Write-Host "Tache obsolete supprimee : $($task.TaskName)"
        } catch {
            Write-Host "Impossible de supprimer la tache : $($task.TaskName)"
            $failed = $true
        }
    }
}

if ($failed) {
    exit 1
}

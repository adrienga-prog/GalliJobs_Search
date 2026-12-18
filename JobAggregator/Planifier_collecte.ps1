param(
    [int]$Heures = 0,
    [string[]]$Profils = @(),
    [switch]$Exclusif,
    [switch]$ResetChrono,
    [switch]$WhatIf
)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path

# Les taches planifiees passent par un lanceur VBS : le script .bat garde sa
# console (sortie redirigee vers le journal) mais aucune fenetre ne s'affiche.
# Le processus python reste visible dans le Gestionnaire des taches.
$launcher = Join-Path $root "Lancer_collecte_cachee.vbs"

# PowerShell appelé avec -File reçoit « exemple,autre » comme une seule
# chaîne : on la découpe pour accepter une liste séparée par des virgules
# (utilisé par le recalage après une collecte manuelle).
$Profils = @($Profils | ForEach-Object { $_ -split ',' } | Where-Object { $_ })

# Un profil est planifié quand son script Collecte_<profil>.bat existe. Sa
# fréquence vient de son settings.json (section schedule.interval_hours) ;
# -Heures force la même fréquence pour tous les profils. Aucune heure de départ
# n'est stockée : le profil démarre ~1 minute après le script ; si plusieurs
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

        # Un profil désactivé depuis l'interface n'est pas reprogrammé.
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

# Le décalage de 10 minutes s'applique aux profils réellement sélectionnés,
# dans l'ordre alphabétique.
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
    $trigger = "toutes les $($profile.Hours) h, premier lancement $start"

    if ($WhatIf) {
        $command = "schtasks /Create /SC MINUTE /MO $minutes /TN `"$taskName`" /TR `"$root\$($profile.Bat)`" /ST $start /F"
        Write-Host $command
        if (Test-Path -LiteralPath $launcher) {
            Write-Host ("  action masquee : wscript.exe `"" + $launcher + "`" `"" + $root + "\" + $profile.Bat + "`"")
        }
    } else {
        Write-Host "Creation de la tache : $taskName ($trigger)"
        & schtasks /Create /SC MINUTE /MO $minutes /TN "$taskName" /TR "`"$root\$($profile.Bat)`"" /ST $start /F
        $created = ($LASTEXITCODE -eq 0)
        if ($created -and (Test-Path -LiteralPath $launcher)) {
            # schtasks retire les guillemets de /TR : l'action est reposee via
            # PowerShell pour que les chemins restent proteges (dossier avec
            # espaces). Le declencheur et les reglages de la tache sont conserves.
            try {
                $batPath = Join-Path $root $profile.Bat
                $task = Get-ScheduledTask -TaskName $taskName -ErrorAction Stop
                $hidden = New-ScheduledTaskAction -Execute "wscript.exe" `
                    -Argument ('"' + $launcher + '" "' + $batPath + '"')
                $task.Actions = @($hidden)
                Register-ScheduledTask -TaskName $taskName -InputObject $task -Force | Out-Null
            } catch {
                Write-Host "Action masquee non appliquee : la tache lance le .bat directement."
            }
        }
        if (-not $created) {
            $failed = $true
        }
    }
}

# -Profils limite la creation aux profils demandes ; les autres taches ne
# sont supprimees que si -Exclusif est precise.
if ($Profils.Count -gt 0 -and $Exclusif) {
    $excluded = $allProfiles | Where-Object { $Profils -notcontains $_.Name }
    foreach ($profile in $excluded) {
        $name = "GalliJobs Search - " + $profile.Name
        if ($WhatIf) {
            Write-Host "Tache a supprimer si presente : $name"
        } else {
            & schtasks /Delete /TN "$name" /F 2>$null | Out-Null
        }
    }
}

# Supprime les tâches des profils qui n'ont plus de script de collecte
# (profil renommé ou supprimé).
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
        Write-Host "Tache sans profil a supprimer : $($task.TaskName)"
    } else {
        try {
            Unregister-ScheduledTask -TaskName $task.TaskName -Confirm:$false -ErrorAction Stop
            Write-Host "Tache sans profil supprimee : $($task.TaskName)"
        } catch {
            Write-Host "Impossible de supprimer la tache : $($task.TaskName)"
            $failed = $true
        }
    }
}

if ($failed) {
    exit 1
}

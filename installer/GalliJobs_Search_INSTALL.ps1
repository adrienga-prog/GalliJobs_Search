param(
    [ValidateSet("Menu", "Install", "Update", "Repair", "Uninstall")]
    [string]$Action = "Menu",
    [string]$InstallDir = "",
    [string]$SourceZip = "",
    [string]$RepoUrl = "",
    [switch]$Silent,
    [switch]$NoData,
    [switch]$ImportData,
    [switch]$NoAutostart,
    [switch]$NoShortcuts,
    [switch]$NoLaunch,
    [switch]$PurgeData,
    [switch]$RemoveSource,
    [switch]$SkipTasks,
    [switch]$NoBrowser,
    [switch]$InstallBrowser,
    [switch]$NoPause,
    [switch]$Force,
    [switch]$DryRun
)

# GalliJobs Search - installateur / gestionnaire d'installation.
# ASCII uniquement : Windows PowerShell 5.1 lit ce fichier sans probleme.
# Actions : Menu (defaut), Install, Update, Repair, Uninstall.

$ErrorActionPreference = "Stop"

$script:Product = "GalliJobs Search"
$script:Version = "1.6.1"
# Les scripts de gestion vivent dans installer/ ; le projet (JobAggregator) est
# dans le dossier parent. Un script place a la racine du projet reste accepte
# (installations existantes, copies anciennes du depot).
$script:Root = $PSScriptRoot
if (-not (Test-Path -LiteralPath (Join-Path $script:Root "JobAggregator\main.py"))) {
    $parent = Split-Path -Parent $script:Root
    if ($parent -and (Test-Path -LiteralPath (Join-Path $parent "JobAggregator\main.py"))) {
        $script:Root = $parent
    }
}
# Le fichier VERSION de la racine fait foi : il est copie dans l'installation
# et lu par JobAggregator/updater.py pour detecter les nouvelles versions.
$versionFile = Join-Path $script:Root "VERSION"
if (-not (Test-Path -LiteralPath $versionFile)) {
    $versionFile = Join-Path $PSScriptRoot "VERSION"
}
if (Test-Path -LiteralPath $versionFile) {
    $value = (Get-Content -LiteralPath $versionFile -TotalCount 1).Trim()
    if ($value) { $script:Version = $value }
}
$script:RegPath = "HKCU:\Software\GalliJobs Search"
$script:TaskPrefix = "GalliJobs Search - "
$script:InterfaceTask = "GalliJobs Interface"
$script:MarkerName = ".galli_jobs_install.json"
$script:DefaultDir = "C:\GalliJobs_Search"
$script:TempSource = $null
# Une action du menu qui echoue est signalee par le code de sortie.
$script:MenuFailed = $false
# Depot officiel utilise pour une mise a jour sans copie locale (archive de la
# branche main). Les installations faites depuis un dossier source gardent
# leur source locale, et un depot Git est mis a jour par git pull.
$script:DefaultRepoUrl = "https://github.com/adrienga-prog/GalliJobs_Search/archive/refs/heads/main.zip"

function Write-Title {
    param([string]$Text)
    Write-Host ""
    Write-Host ("=" * 72) -ForegroundColor Cyan
    Write-Host ("  " + $Text) -ForegroundColor Cyan
    Write-Host ("=" * 72) -ForegroundColor Cyan
}

function Write-Step {
    param([string]$Text)
    Write-Host ""
    Write-Host (">> " + $Text) -ForegroundColor Yellow
}

function Write-Ok {
    param([string]$Text)
    Write-Host ("   OK  " + $Text) -ForegroundColor Green
}

function Write-Warn {
    param([string]$Text)
    Write-Host ("   !   " + $Text) -ForegroundColor Yellow
}

function Write-Err {
    param([string]$Text)
    Write-Host ("   X   " + $Text) -ForegroundColor Red
}

function Read-YesNo {
    param([string]$Question, [bool]$Default = $true)
    if ($script:Silent) { return $Default }
    $suffix = "[O/n]"
    if (-not $Default) { $suffix = "[o/N]" }
    while ($true) {
        $answer = Read-Host ($Question + " " + $suffix)
        if ([string]::IsNullOrWhiteSpace($answer)) { return $Default }
        switch ($answer.Trim().ToLowerInvariant()) {
            "o" { return $true }
            "oui" { return $true }
            "y" { return $true }
            "yes" { return $true }
            "n" { return $false }
            "non" { return $false }
            "no" { return $false }
            default { Write-Warn "Repondez par O (oui) ou N (non)." }
        }
    }
}

function Read-Menu {
    param([string[]]$Options, [int]$Default = 1)
    if ($script:Silent) { return $Default }
    Write-Host ""
    for ($index = 0; $index -lt $Options.Count; $index++) {
        Write-Host ("  " + ($index + 1) + ". " + $Options[$index])
    }
    while ($true) {
        $answer = Read-Host ("Choix [" + $Default + "]")
        if ([string]::IsNullOrWhiteSpace($answer)) { return $Default }
        $number = 0
        if ([int]::TryParse($answer.Trim(), [ref]$number) -and
            $number -ge 1 -and $number -le $Options.Count) {
            return $number
        }
        Write-Warn "Choix invalide."
    }
}

function Resolve-FullPath {
    param([string]$Path)
    if ([string]::IsNullOrWhiteSpace($Path)) { return $null }
    $expanded = [Environment]::ExpandEnvironmentVariables($Path.Trim().Trim('"'))
    if (-not [IO.Path]::IsPathRooted($expanded)) {
        $expanded = Join-Path (Get-Location).Path $expanded
    }
    return [IO.Path]::GetFullPath($expanded)
}

function Test-AppDir {
    param([string]$Dir)
    if ([string]::IsNullOrWhiteSpace($Dir)) { return $false }
    return (Test-Path -LiteralPath (Join-Path $Dir "JobAggregator\main.py"))
}

function Get-MarkerPath {
    param([string]$Dir)
    return (Join-Path $Dir $script:MarkerName)
}

function Read-InstallMarker {
    param([string]$Dir)
    $path = Get-MarkerPath $Dir
    if (-not (Test-Path -LiteralPath $path)) { return $null }
    try {
        return (Get-Content -LiteralPath $path -Raw | ConvertFrom-Json)
    } catch {
        return $null
    }
}

function Get-InstalledDir {
    try {
        $value = (Get-ItemProperty -Path $script:RegPath -Name InstallDir -ErrorAction Stop).InstallDir
        $resolved = Resolve-FullPath $value
        if ($resolved -and (Test-AppDir $resolved)) { return $resolved }
    } catch {
        # pas de cle de registre : on cherche un marqueur local
    }

    $candidates = @()
    if (Test-AppDir $script:Root) { $candidates += $script:Root }
    $candidates += $script:DefaultDir
    $programs = Join-Path $env:LOCALAPPDATA "Programs"
    if (Test-Path -LiteralPath $programs) {
        foreach ($child in (Get-ChildItem -LiteralPath $programs -Directory -ErrorAction SilentlyContinue)) {
            $candidates += $child.FullName
        }
    }
    foreach ($candidate in $candidates) {
        $resolved = Resolve-FullPath $candidate
        if (-not $resolved) { continue }
        $marker = Read-InstallMarker $resolved
        if ($marker -and (Test-AppDir $resolved)) { return $resolved }
    }
    return $null
}

function Resolve-InstallSource {
    param([string]$Dir, [string]$Source, $Marker)
    # Une mise a jour ne peut pas venir du dossier installe lui-meme : on
    # ignore cette source, puis on reprend le dossier source enregistre dans
    # le marqueur s'il existe encore (installation faite depuis une archive).
    $dirFull = [IO.Path]::GetFullPath($Dir).TrimEnd('\')
    $candidates = @()
    if (-not [string]::IsNullOrWhiteSpace($Source)) { $candidates += $Source }
    $recorded = $null
    if ($Marker -and $Marker.source_dir) {
        $recorded = [string]$Marker.source_dir
        if (-not [string]::IsNullOrWhiteSpace($recorded)) { $candidates += $recorded }
    }
    foreach ($candidate in $candidates) {
        if (-not (Test-Path -LiteralPath $candidate)) { continue }
        $candidateFull = $null
        try {
            $candidateFull = [IO.Path]::GetFullPath($candidate).TrimEnd('\')
        } catch {
            continue
        }
        if ($candidateFull -eq $dirFull) { continue }
        return $candidateFull
    }
    if (-not [string]::IsNullOrWhiteSpace($recorded) -and -not (Test-Path -LiteralPath $recorded)) {
        Write-Warn ("Dossier source enregistre introuvable : " + $recorded)
    }
    return $null
}

function Save-InstallMarker {
    param([string]$Dir, [string]$Source)
    $now = (Get-Date).ToString("o")
    $existing = Read-InstallMarker $Dir
    $installedAt = $now
    if ($existing -and $existing.installed_at) { $installedAt = [string]$existing.installed_at }
    # Une mise a jour sans source explicite (git pull) ne doit pas effacer le
    # dossier source enregistre : il sert a reparer et a desinstaller.
    $sourceValue = $Source
    if ([string]::IsNullOrWhiteSpace($sourceValue) -and $existing -and $existing.source_dir) {
        $sourceValue = [string]$existing.source_dir
    }
    $payload = [ordered]@{
        product = $script:Product
        version = $script:Version
        install_dir = $Dir
        source_dir = $sourceValue
        installed_at = $installedAt
        updated_at = $now
        python = (Get-VenvPython $Dir)
    }
    $json = ($payload | ConvertTo-Json -Depth 4)
    $encoding = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText((Get-MarkerPath $Dir), $json + "`n", $encoding)
}

function Save-Registry {
    param([string]$Dir)
    New-Item -Path $script:RegPath -Force | Out-Null
    $current = $null
    try { $current = Get-ItemProperty -Path $script:RegPath -ErrorAction Stop } catch { }
    if (-not $current -or -not $current.InstallDate) {
        Set-ItemProperty -Path $script:RegPath -Name InstallDate -Value ((Get-Date).ToString("s"))
    }
    Set-ItemProperty -Path $script:RegPath -Name InstallDir -Value $Dir
    Set-ItemProperty -Path $script:RegPath -Name Version -Value $script:Version
    Set-ItemProperty -Path $script:RegPath -Name UpdatedAt -Value ((Get-Date).ToString("s"))
}

function Remove-RegistryInstall {
    if (Test-Path -Path $script:RegPath) {
        Remove-Item -Path $script:RegPath -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Get-VenvPython {
    param([string]$Dir)
    return (Join-Path $Dir "JobAggregator\.venv\Scripts\python.exe")
}

function Stop-GalliJobs {
    param([string]$Dir)
    $needle = [IO.Path]::GetFullPath($Dir).TrimEnd('\')
    $boundary = $needle + "\"
    $connection = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    $ownedPort = $false
    if ($connection) {
        $serverPid = [int]$connection.OwningProcess
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $serverPid" -ErrorAction SilentlyContinue
        if ($process -and $process.CommandLine -and
            $process.CommandLine.IndexOf($boundary, [StringComparison]::OrdinalIgnoreCase) -ge 0) {
            $ownedPort = $true
            $stopper = Join-Path $Dir "JobAggregator\Arreter_serveur.ps1"
            if (Test-Path -LiteralPath $stopper) {
                & powershell -NoProfile -ExecutionPolicy Bypass -File $stopper -Port 8000 | Out-Null
            } else {
                Stop-Process -Id $serverPid -Force -ErrorAction SilentlyContinue
            }
        } else {
            Write-Warn "Le port 8000 est utilise par une autre installation : elle reste active."
        }
    }

    try {
        Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
            Where-Object {
                # La mise a jour tourne dans un python de l'installation : la
                # tuer arreterait l'installation elle-meme.
                -not ($_.CommandLine -and
                    $_.CommandLine.IndexOf("update_helper.py", [StringComparison]::OrdinalIgnoreCase) -ge 0) -and
                (($_.CommandLine -and
                    $_.CommandLine.IndexOf($boundary, [StringComparison]::OrdinalIgnoreCase) -ge 0) -or
                ($_.ExecutablePath -and
                    $_.ExecutablePath.StartsWith($boundary, [StringComparison]::OrdinalIgnoreCase)))
            } |
            ForEach-Object {
                Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
            }
    } catch {
        Write-Warn "Arret automatique impossible : fermez l'interface a la main."
    }
    if ($ownedPort) { Write-Ok "Serveur de l'installation arrete." }
}

function Test-SafeTarget {
    param([string]$Target)
    if ([string]::IsNullOrWhiteSpace($Target)) { return $false }
    $cleaned = [Environment]::ExpandEnvironmentVariables($Target.Trim().Trim('"'))
    # Un chemin relatif, ou un lecteur seul ("C:"), depend du dossier courant :
    # il ne designe jamais un dossier d'installation, donc jamais une cible de
    # suppression.
    if ($cleaned -match '^[A-Za-z]:$') { return $false }
    if (-not [IO.Path]::IsPathRooted($cleaned)) { return $false }
    $full = $null
    try {
        $full = [IO.Path]::GetFullPath($cleaned).TrimEnd('\')
    } catch {
        # Chemin invalide : on refuse la suppression plutot que d'echouer.
        return $false
    }
    # Racine d'un disque (C: ou C:\) : jamais un dossier d'installation.
    if ($full -match '^[A-Za-z]:$') { return $false }
    # Refuse les dossiers systeme, mais aussi leurs parents : C:\Users est
    # refuse car il contient le profil, C:\Apps reste un dossier valide.
    # (Pas de $env:SystemDrive ici : la variable peut etre detournee ; les
    # racines de disque sont deja refusees par le test ci-dessus.)
    $forbidden = @(
        $env:SystemRoot, $env:ProgramFiles, ${env:ProgramFiles(x86)},
        $env:ProgramData, $env:USERPROFILE, $env:LOCALAPPDATA, $env:APPDATA, $env:PUBLIC
    )
    foreach ($item in $forbidden) {
        if ([string]::IsNullOrWhiteSpace($item)) { continue }
        $protected = $null
        try {
            $protected = [IO.Path]::GetFullPath($item).TrimEnd('\')
        } catch {
            continue
        }
        if ($full -eq $protected) { return $false }
        if ($protected.StartsWith($full + '\', [StringComparison]::OrdinalIgnoreCase)) {
            return $false
        }
    }
    return $true
}

function Test-PythonCandidate {
    param([string]$Exe, [string[]]$PrefixArgs)
    if ([string]::IsNullOrWhiteSpace($Exe) -or -not (Test-Path -LiteralPath $Exe)) {
        return $false
    }
    $testArgs = @($PrefixArgs) + @(
        "-c",
        "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
    )
    try {
        & $Exe @testArgs *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

function Get-SystemPython {
    $candidates = @()
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py -and $py.Source) {
        $candidates += @{ Exe = $py.Source; Args = @("-3") }
    }
    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python -and $python.Source) {
        $candidates += @{ Exe = $python.Source; Args = @() }
    }
    foreach ($version in @("313", "312", "311", "310")) {
        $path = Join-Path $env:LOCALAPPDATA ("Programs\Python\Python" + $version + "\python.exe")
        if (Test-Path -LiteralPath $path) {
            $candidates += @{ Exe = $path; Args = @() }
        }
    }

    foreach ($candidate in $candidates) {
        if (-not (Test-PythonCandidate $candidate.Exe $candidate.Args)) { continue }
        $versionArgs = @($candidate.Args) + @(
            "-c",
            "import sys; print(str(sys.version_info[0])+'.'+str(sys.version_info[1]))"
        )
        $version = ""
        try {
            $version = (& $candidate.Exe @versionArgs 2>$null | Select-Object -Last 1)
        } catch {
            $version = "?"
        }
        return @{
            Exe = $candidate.Exe
            Args = $candidate.Args
            Version = ([string]$version).Trim()
        }
    }
    return $null
}

function Install-PythonWithWinget {
    if ($script:Silent) { return $null }
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget -or -not $winget.Source) { return $null }
    if (-not (Read-YesNo "Python 3.13 n'est pas installe. L'installer automatiquement avec winget ?" $true)) {
        return $null
    }

    Write-Step "Installation de Python 3.13 avec winget..."
    & $winget.Source install --id Python.Python.3.13 -e --scope user `
        --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
        Write-Warn "Installation utilisateur refusee ; nouvelle tentative sans --scope."
        & $winget.Source install --id Python.Python.3.13 -e `
            --accept-package-agreements --accept-source-agreements
    }
    return (Get-SystemPython)
}

function Resolve-Python {
    $python = Get-SystemPython
    if (-not $python) { $python = Install-PythonWithWinget }
    if (-not $python) {
        throw "Python 3.10 ou plus recent est requis. Installez-le depuis https://www.python.org/downloads/windows/ puis relancez l'installateur."
    }
    Write-Ok ("Python " + $python.Version + " : " + $python.Exe)
    return $python
}

function Invoke-Robocopy {
    param(
        [string]$Source,
        [string]$Destination,
        [string[]]$ExcludeDirs = @()
    )
    if (-not (Test-Path -LiteralPath $Source)) { return $true }
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null

    $arguments = @(
        $Source, $Destination, "/E", "/R:1", "/W:1", "/MT:8",
        "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/XF", "*.pyc", "*.tmp",
        "Collecte_*.bat"
    )
    if ($ExcludeDirs.Count -gt 0) {
        $arguments += "/XD"
        $arguments += $ExcludeDirs
    }
    & robocopy @arguments | Out-Null
    return ($LASTEXITCODE -lt 8)
}

function Copy-Application {
    param(
        [string]$Source,
        [string]$Destination,
        [bool]$ImportData,
        [bool]$IncludeGit
    )
    $srcApp = Join-Path $Source "JobAggregator"
    $dstApp = Join-Path $Destination "JobAggregator"
    if (-not (Test-Path -LiteralPath $srcApp)) {
        # Robocopy renvoie 0 quand la source n'existe pas : ce test evite une
        # copie vide annoncee comme reussie.
        throw "Dossier source introuvable : $srcApp"
    }
    $srcFull = [IO.Path]::GetFullPath($srcApp).TrimEnd('\')
    $dstFull = [IO.Path]::GetFullPath($dstApp).TrimEnd('\')
    if ($srcFull -ne $dstFull) {
        Write-Step "Copie des fichiers du programme..."
        $exclude = @(
            (Join-Path $srcApp "data"),
            (Join-Path $srcApp "logs"),
            (Join-Path $srcApp "__pycache__"),
            (Join-Path $srcApp ".venv"),
            (Join-Path $srcApp ".git")
        )
        if (-not (Invoke-Robocopy $srcApp $dstApp $exclude)) {
            throw "La copie des fichiers a echoue (robocopy)."
        }
        Write-Ok "Programme copie dans $dstApp"
    }

    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    # Journal de developpement permanent : le dossier existe des l'installation,
    # avant meme le premier demarrage de l'interface.
    New-Item -ItemType Directory -Path (Join-Path $Destination "logdev_temp") -Force | Out-Null
    foreach ($relative in @(
        "Manual.html",
        "VERSION",
        "GalliJobs_Search_INSTALL.exe",
        "GalliJobs_Search_INSTALL.bat",
        "installer\GalliJobs_Search_INSTALL.ps1",
        "GalliJobs_Search_UNINSTALL.exe",
        "GalliJobs_Search_UNINSTALL.bat",
        "installer\GalliJobs_Search_UNINSTALL.ps1",
        ".gitignore"
    )) {
        # La destination garde ces fichiers a la racine de l'installation ; la
        # source est dans installer/ (ou a la racine pour une ancienne copie).
        $name = Split-Path -Leaf $relative
        $candidates = @($relative)
        if ($relative -like "installer\*") { $candidates += $name }
        foreach ($candidate in $candidates) {
            $from = Join-Path $Source $candidate
            if (Test-Path -LiteralPath $from) {
                Copy-Item -LiteralPath $from -Destination (Join-Path $Destination $name) -Force
                break
            }
        }
    }

    if ($IncludeGit) {
        $sourceGit = Join-Path $Source ".git"
        if (Test-Path -LiteralPath $sourceGit) {
            Write-Step "Copie de l'historique Git..."
            if (Invoke-Robocopy $sourceGit (Join-Path $Destination ".git")) {
                Write-Ok "Historique Git copie (les mises a jour pourront utiliser git pull)."
            } else {
                Write-Warn "Historique Git non copie."
            }
        }
    }

    if ($ImportData) {
        $sourceData = Join-Path $srcApp "data"
        if (Test-Path -LiteralPath $sourceData) {
            Write-Step "Importation des donnees et des reglages existants..."
            if (Invoke-Robocopy $sourceData (Join-Path $dstApp "data")) {
                Write-Ok "Donnees importees (profils, historiques, webhook, cookie)."
            } else {
                Write-Warn "Certaines donnees n'ont pas pu etre copiees."
            }
        }
    }
}

# Navigateur utilise par APEC et Jooble (DataDome, Cloudflare) : un vrai
# navigateur installe sur le poste (le choix final revient a
# JobAggregator/browser_choice.py), sinon le Chromium de Playwright.
$script:BrowserPaths = @(
    "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    "%LocalAppData%\Microsoft\Edge\Application\msedge.exe",
    "%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    "%LocalAppData%\Google\Chrome\Application\chrome.exe",
    "%ProgramFiles%\Opera\opera.exe",
    "%ProgramFiles(x86)%\Opera\opera.exe",
    "%LocalAppData%\Programs\Opera\opera.exe"
)

function Get-CompatibleBrowser {
    # Nom du premier navigateur utilisable, ou $null.
    foreach ($relative in $script:BrowserPaths) {
        $path = [Environment]::ExpandEnvironmentVariables($relative)
        if (Test-Path -LiteralPath $path) {
            return (Split-Path -Leaf $path)
        }
    }
    # Builds Playwright : Chromium installe par cet installateur, Firefox
    # seulement si l'utilisateur l'a ajoute a la main.
    $roots = @()
    if ($env:LOCALAPPDATA) { $roots += (Join-Path $env:LOCALAPPDATA "ms-playwright") }
    if ($env:USERPROFILE) {
        $roots += (Join-Path $env:USERPROFILE "AppData\Local\ms-playwright")
    }
    foreach ($root in $roots) {
        if (-not (Test-Path -LiteralPath $root)) { continue }
        foreach ($sub in @("chromium-*\chrome-win64\chrome.exe", "chromium-*\chrome-win\chrome.exe", "firefox-*\firefox\firefox.exe")) {
            $pattern = Join-Path $root $sub
            $found = Get-ChildItem -Path $pattern -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($found) { return $found.Name }
        }
    }
    return $null
}

function Install-Browser {
    param([string]$Dir)
    $browser = Get-CompatibleBrowser
    if ($browser) {
        Write-Ok ("Navigateur pour APEC et Jooble : " + $browser + ".")
        return
    }
    if ($NoBrowser) {
        Write-Warn "Aucun navigateur compatible : APEC et Jooble resteront indisponibles (option -NoBrowser)."
        return
    }
    Write-Step "Aucun navigateur detecte (APEC et Jooble en ont besoin)."
    $venvPython = Get-VenvPython $Dir
    if (-not (Test-Path -LiteralPath $venvPython)) {
        Write-Warn "Environnement Python introuvable : etape navigateur ignoree."
        return
    }
    if ($script:Silent -and -not $InstallBrowser) {
        Write-Warn ("Etape ignoree (mode silencieux). Pour l'ajouter : " + $venvPython + " -m playwright install chromium")
        return
    }
    if (-not $InstallBrowser) {
        $question = "Installer Chromium pour Playwright (environ 150 Mo, une seule fois) ?"
        if (-not (Read-YesNo $question $true)) {
            Write-Warn "Etape ignoree : APEC et Jooble resteront indisponibles tant qu'aucun navigateur n'est installe."
            return
        }
    }
    Write-Step "Installation de Chromium pour Playwright..."
    & $venvPython -m playwright install chromium
    if ($LASTEXITCODE -ne 0) {
        Write-Warn "Installation de Chromium impossible (connexion Internet ?). Relancez l'installateur (option Reparer) pour reessayer."
        return
    }
    $browser = Get-CompatibleBrowser
    if ($browser) {
        Write-Ok ("Chromium installe pour Playwright (" + $browser + ").")
    } else {
        Write-Warn "Chromium installe mais non detecte par l'installateur."
    }
}

function Install-Dependencies {
    param([string]$Dir, [hashtable]$Python)
    $app = Join-Path $Dir "JobAggregator"
    $requirements = Join-Path $app "requirements.txt"
    if (-not (Test-Path -LiteralPath $requirements)) {
        throw "Fichier introuvable : $requirements"
    }
    $venv = Join-Path $app ".venv"
    $venvPython = Get-VenvPython $Dir
    if (-not (Test-Path -LiteralPath $venvPython)) {
        Write-Step "Creation de l'environnement Python (.venv)..."
        $venvArgs = @($Python.Args) + @("-m", "venv", $venv)
        & $Python.Exe @venvArgs
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $venvPython)) {
            throw "Creation du venv impossible."
        }
        Write-Ok "Environnement cree : $venv"
    }

    Write-Step "Mise a jour de pip..."
    & $venvPython -m pip install --upgrade pip --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) { Write-Warn "Mise a jour de pip ignoree." }

    Write-Step "Installation des dependances (cela peut prendre quelques minutes)..."
    & $venvPython -m pip install -r $requirements --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) {
        throw "L'installation des dependances a echoue. Verifiez la connexion Internet, puis relancez l'installateur (option Reparer)."
    }

    Write-Step "Verification des modules..."
    & $venvPython -c "import jobspy, pandas, requests, bs4, curl_cffi, pystray, PIL, playwright; print('modules OK')"
    if ($LASTEXITCODE -ne 0) {
        throw "Des modules Python sont manquants apres l'installation."
    }
    Write-Ok "Dependances installees et verifiees."

    # Navigateur pour APEC et Jooble : facultatif, jamais bloquant.
    Install-Browser $Dir
}

function Get-CollecteBatContent {
    param([string]$Slug)
    $content = @"
@echo off
setlocal
cd /d "%~dp0"
title GalliJobs Search - collecte $Slug
if not exist "logs" mkdir "logs"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"
"%PYTHON%" main.py --profile $Slug %* >> "logs\collecte_$Slug.log" 2>&1
"@
    return ($content -replace "`r?`n", "`r`n")
}

function Test-CollecteBatUpToDate {
    param([string]$Path, [string]$Slug)
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    try {
        $current = [IO.File]::ReadAllText($Path)
    } catch {
        return $false
    }
    # Ignore le BOM et les fins de ligne finales avant comparaison.
    $current = $current.TrimStart([char]0xFEFF) -replace "`r?`n", "`r`n"
    $expected = Get-CollecteBatContent $Slug
    return ($current.TrimEnd("`r", "`n") -eq $expected.TrimEnd("`r", "`n"))
}

function Write-CollecteBat {
    param([string]$Path, [string]$Slug)
    $encoding = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($Path, (Get-CollecteBatContent $Slug), $encoding)
}

function Repair-CollecteBats {
    param([string]$Dir)
    $app = Join-Path $Dir "JobAggregator"
    $profilesRoot = Join-Path $app "data\profiles"
    if (-not (Test-Path -LiteralPath $profilesRoot)) { return }
    $created = 0
    $updated = 0
    foreach ($profile in (Get-ChildItem -LiteralPath $profilesRoot -Directory -ErrorAction SilentlyContinue)) {
        if ($profile.Name.StartsWith(".")) { continue }
        $bat = Join-Path $app ("Collecte_" + $profile.Name + ".bat")
        $exists = Test-Path -LiteralPath $bat
        # Les scripts de collecte sont generes : chacun est reecrit quand son
        # contenu differe du modele.
        if ($exists -and (Test-CollecteBatUpToDate $bat $profile.Name)) { continue }
        Write-CollecteBat $bat $profile.Name
        if ($exists) { $updated++ } else { $created++ }
    }
    if ($created -gt 0) {
        Write-Ok ("Scripts de collecte crees pour " + $created + " profil(s).")
    }
    if ($updated -gt 0) {
        Write-Ok ("Scripts de collecte mis a jour pour " + $updated + " profil(s).")
    }
}

function Initialize-Data {
    param([string]$Dir)
    # Prepare data/profiles : sur une installation neuve, copie le profil
    # d'exemple livre dans profile_templates/ (aucun profil personnel).
    $app = Join-Path $Dir "JobAggregator"
    $venvPython = Get-VenvPython $Dir
    if (-not (Test-Path -LiteralPath $venvPython)) { return }
    Write-Step "Preparation des profils..."
    Push-Location $app
    try {
        & $venvPython -c "import profiles; profiles.ensure_profiles(); print('profils OK')"
        if ($LASTEXITCODE -ne 0) {
            Write-Warn "Initialisation des profils ignoree (elle sera refaite au premier lancement)."
        } else {
            Write-Ok "Profils prets (profil d'exemple boulanger sur une installation neuve)."
        }
    } catch {
        Write-Warn ("Initialisation des profils ignoree : " + $_.Exception.Message)
    } finally {
        Pop-Location
    }
}

function Get-SourceRoot {
    $explicitSource = (-not [string]::IsNullOrWhiteSpace($SourceZip)) -or (-not [string]::IsNullOrWhiteSpace($RepoUrl))
    if (-not $explicitSource -and (Test-AppDir $script:Root)) { return $script:Root }

    if (-not [string]::IsNullOrWhiteSpace($SourceZip)) {
        $zip = Resolve-FullPath $SourceZip
        if (-not (Test-Path -LiteralPath $zip)) { throw "Archive introuvable : $zip" }
        $destination = Join-Path $env:TEMP ("GalliJobsSource_" + [guid]::NewGuid().ToString("N"))
        Expand-Archive -LiteralPath $zip -DestinationPath $destination -Force
        $script:TempSource = $destination
        if (Test-AppDir $destination) { return $destination }
        $found = Get-ChildItem -LiteralPath $destination -Directory -Recurse -Depth 2 -ErrorAction SilentlyContinue |
            Where-Object { Test-AppDir $_.FullName } |
            Select-Object -First 1
        if ($found) { return $found.FullName }
        throw "L'archive ne contient pas le dossier JobAggregator."
    }

    $url = $RepoUrl
    if ([string]::IsNullOrWhiteSpace($url)) { $url = $script:DefaultRepoUrl }
    if (-not [string]::IsNullOrWhiteSpace($url)) {
        $destination = Join-Path $env:TEMP ("GalliJobsRepo_" + [guid]::NewGuid().ToString("N"))
        $script:TempSource = $destination
        if ($url -match '\.zip($|\?)') {
            $zipPath = Join-Path $env:TEMP "GalliJobsSource.zip"
            Invoke-WebRequest -Uri $url -OutFile $zipPath -UseBasicParsing
            Expand-Archive -LiteralPath $zipPath -DestinationPath $destination -Force
            # L'archive ne sert qu'a l'extraction : elle ne reste pas dans TEMP.
            Remove-Item -LiteralPath $zipPath -Force -ErrorAction SilentlyContinue
        } else {
            $git = Get-Command git -ErrorAction SilentlyContinue
            if (-not $git -or -not $git.Source) {
                throw "Git est requis pour cloner le depot. Installez Git for Windows ou fournissez une archive ZIP avec -SourceZip."
            }
            & $git.Source clone --depth 1 $url $destination
            if ($LASTEXITCODE -ne 0) { throw "Le clone du depot a echoue." }
        }
        if (Test-AppDir $destination) { return $destination }
        $found = Get-ChildItem -LiteralPath $destination -Directory -Recurse -Depth 2 -ErrorAction SilentlyContinue |
            Where-Object { Test-AppDir $_.FullName } |
            Select-Object -First 1
        if ($found) { return $found.FullName }
        throw "Le depot telecharge ne contient pas le dossier JobAggregator."
    }

    if (Test-AppDir $script:Root) { return $script:Root }
    return $null
}

function Get-ShortcutPaths {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $programs = [Environment]::GetFolderPath("Programs")
    return @{
        DesktopApp = Join-Path $desktop "GalliJobs Search.lnk"
        DesktopUninstall = Join-Path $desktop "Desinstaller GalliJobs Search.lnk"
        StartFolder = Join-Path $programs "GalliJobs Search"
    }
}

function New-Shortcut {
    param(
        [string]$Path,
        [string]$Target,
        [string]$WorkingDirectory,
        [string]$Description,
        [string]$Icon = "",
        [string]$Arguments = ""
    )
    $shell = New-Object -ComObject WScript.Shell
    try {
        $shortcut = $shell.CreateShortcut($Path)
        $shortcut.TargetPath = $Target
        $shortcut.WorkingDirectory = $WorkingDirectory
        $shortcut.Description = $Description
        if (-not [string]::IsNullOrWhiteSpace($Arguments)) {
            $shortcut.Arguments = $Arguments
        }
        if (-not [string]::IsNullOrWhiteSpace($Icon)) {
            $shortcut.IconLocation = $Icon
        }
        $shortcut.Save()
    } finally {
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($shell)
    }
}

function Get-AppIcon {
    param([string]$AppDir)
    $icon = Join-Path $AppDir "Img\GalliJobs.ico"
    if (Test-Path -LiteralPath $icon) { return $icon }
    # Repli : icone "batiment" de Windows (Work Folders), sinon mallette.
    $workfolders = Join-Path $env:SystemRoot "System32\WorkfoldersControl.dll"
    if (Test-Path -LiteralPath $workfolders) { return ($workfolders + ",0") }
    return (Join-Path $env:SystemRoot "System32\shell32.dll,30")
}

function Get-UninstallIcon {
    param([string]$AppDir)
    $icon = Join-Path $AppDir "Img\GalliJobs_Uninstall.ico"
    if (Test-Path -LiteralPath $icon) { return $icon }
    # Repli : icone de corbeille de Windows.
    return (Join-Path $env:SystemRoot "System32\shell32.dll,31")
}

function New-AppShortcuts {
    param([string]$Dir)
    $app = Join-Path $Dir "JobAggregator"
    $launcher = Join-Path $app "Demarrer_interface.bat"
    $manual = Join-Path $Dir "Manual.html"
    $manager = Join-Path $Dir "GalliJobs_Search_INSTALL.exe"
    if (-not (Test-Path -LiteralPath $manager)) {
        $manager = Join-Path $Dir "GalliJobs_Search_INSTALL.bat"
    }
    $uninstaller = Join-Path $Dir "GalliJobs_Search_UNINSTALL.ps1"
    if (-not (Test-Path -LiteralPath $launcher)) { return }

    $icon = Get-AppIcon $app
    $uninstallIcon = Get-UninstallIcon $app
    $paths = Get-ShortcutPaths
    New-Item -ItemType Directory -Path $paths.StartFolder -Force | Out-Null
    # Bureau : lancer l'interface + supprimer le programme (icone rouge).
    New-Shortcut $paths.DesktopApp $launcher $app "GalliJobs Search - interface de reglages" $icon
    New-Shortcut (Join-Path $paths.StartFolder "GalliJobs Search.lnk") $launcher $app "GalliJobs Search - interface de reglages" $icon
    if (Test-Path -LiteralPath $manual) {
        New-Shortcut (Join-Path $paths.StartFolder "Manuel.lnk") $manual $Dir "Manuel utilisateur de GalliJobs Search" $icon
    }
    if (Test-Path -LiteralPath $manager) {
        New-Shortcut (Join-Path $paths.StartFolder "Gerer l'installation.lnk") $manager $Dir "Mettre a jour, reparer ou desinstaller GalliJobs Search" $icon
    }
    if (Test-Path -LiteralPath $uninstaller) {
        $powershell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
        if (-not (Test-Path -LiteralPath $powershell)) { $powershell = "powershell.exe" }
        $uninstallArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$uninstaller`""
        $uninstallName = "Desinstaller GalliJobs Search.lnk"
        New-Shortcut (Join-Path $paths.StartFolder $uninstallName) $powershell $Dir "Supprimer GalliJobs Search et toutes ses donnees" $uninstallIcon $uninstallArgs
        New-Shortcut $paths.DesktopUninstall $powershell $Dir "Supprimer GalliJobs Search et toutes ses donnees" $uninstallIcon $uninstallArgs
    }
    Write-Ok "Raccourcis crees (Bureau et menu Demarrer)."
}

function Remove-AppShortcuts {
    # Tous les emplacements possibles : profil courant, Bureau public, menus
    # Demarrer utilisateur et commun, barre des taches epinglee. Une ancienne
    # installation, un autre profil ou un Bureau redirige (OneDrive) peut avoir
    # laisse ses raccourcis ailleurs.
    $locations = @(
        [Environment]::GetFolderPath("Desktop"),
        [Environment]::GetFolderPath("CommonDesktopDirectory"),
        [Environment]::GetFolderPath("Programs"),
        [Environment]::GetFolderPath("CommonPrograms"),
        (Join-Path $env:APPDATA "Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar")
    ) | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -Unique

    # Dossiers du menu Demarrer (raccourcis et manuel).
    foreach ($root in @([Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("CommonPrograms"))) {
        if (-not $root) { continue }
        $folder = Join-Path $root "GalliJobs Search"
        if (Test-Path -LiteralPath $folder) {
            Remove-Item -LiteralPath $folder -Recurse -Force -ErrorAction SilentlyContinue
        }
    }

    # Fichiers .lnk du programme, ou qu'ils soient.
    $targets = @()
    foreach ($location in $locations) {
        foreach ($pattern in @("GalliJobs*.lnk", "Desinstaller GalliJobs*.lnk")) {
            $targets += @(Get-ChildItem -LiteralPath $location -Filter $pattern -File -ErrorAction SilentlyContinue)
        }
    }
    foreach ($file in ($targets | Sort-Object -Property FullName -Unique)) {
        for ($attempt = 0; $attempt -lt 3; $attempt++) {
            if (-not (Test-Path -LiteralPath $file.FullName)) { break }
            Remove-Item -LiteralPath $file.FullName -Force -ErrorAction SilentlyContinue
            if (-not (Test-Path -LiteralPath $file.FullName)) { break }
            Start-Sleep -Milliseconds 300
        }
    }

    # Verification : ce qui reste est signale, jamais annonce comme supprime.
    $left = @()
    foreach ($location in $locations) {
        foreach ($pattern in @("GalliJobs*.lnk", "Desinstaller GalliJobs*.lnk")) {
            $left += @(Get-ChildItem -LiteralPath $location -Filter $pattern -File -ErrorAction SilentlyContinue |
                ForEach-Object { $_.FullName })
        }
    }
    if ($left.Count -eq 0) {
        Write-Ok "Raccourcis supprimes (Bureau, menu Demarrer, barre des taches)."
    } else {
        foreach ($item in ($left | Select-Object -Unique)) {
            Write-Warn ("Raccourci restant : " + $item)
        }
        Write-Warn "Supprimez ces raccourcis a la main (ils ne pointent plus vers le programme)."
    }
}

function Remove-ScheduledTasks {
    $names = @()
    foreach ($pattern in @($script:TaskPrefix + "*")) {
        try {
            $names += @(Get-ScheduledTask -TaskName $pattern -ErrorAction SilentlyContinue |
                ForEach-Object { $_.TaskName })
        } catch {
            # module indisponible : la boucle schtasks ci-dessous fera le menage
        }
    }
    $names += $script:InterfaceTask
    $unique = $names | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | Select-Object -Unique

    foreach ($name in $unique) {
        $removed = $false
        try {
            Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction Stop
            $removed = $true
        } catch {
            & schtasks /Delete /TN $name /F 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) { $removed = $true }
        }
        if ($removed) {
            Write-Ok ("Tache planifiee supprimee : " + $name)
        }
    }
}

function Enable-Autostart {
    param([string]$Dir)
    $script = Join-Path $Dir "JobAggregator\Installer_demarrage_interface.ps1"
    if (-not (Test-Path -LiteralPath $script)) {
        Write-Warn "Script d'autostart introuvable : $script"
        return
    }
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script
    if ($LASTEXITCODE -ne 0) {
        Write-Warn "Le demarrage automatique n'a pas pu etre installe."
    } else {
        Write-Ok "Demarrage automatique installe (tache GalliJobs Interface)."
    }
}

function Start-Interface {
    param([string]$Dir)
    $app = Join-Path $Dir "JobAggregator"
    $launcher = Join-Path $app "Demarrer_interface.bat"
    if (-not (Test-Path -LiteralPath $launcher)) {
        Write-Warn "Lanceur introuvable : $launcher"
        return
    }
    # Le lanceur demarre l'icone et ouvre la page des que le serveur repond.
    Start-Process -FilePath $launcher -WorkingDirectory $app
    # Le lanceur attend 30 s avant d'abandonner : meme delai ici.
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Milliseconds 500
        if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
            Write-Ok "Interface lancee : http://127.0.0.1:8000/ (page ouverte dans le navigateur)."
            return
        }
    }
    Write-Warn "L'interface ne repond pas sur le port 8000."
    Write-Warn ("Journal : " + (Join-Path $app "logs\interface.log"))
    Write-Host "  Pour voir l'erreur : lancez 'GalliJobs Search.bat' (mode console)."
}

function Show-InstallInfo {
    param([string]$Dir)
    $marker = Read-InstallMarker $Dir
    Write-Host ""
    Write-Host ("  Installation detectee : " + $Dir) -ForegroundColor Green
    if ($marker) {
        if ($marker.version) { Write-Host ("  Version       : " + $marker.version) }
        if ($marker.installed_at) { Write-Host ("  Installee le  : " + $marker.installed_at) }
        if ($marker.updated_at) { Write-Host ("  Mise a jour   : " + $marker.updated_at) }
    } else {
        Write-Host "  (marqueur absent : installation partielle)"
    }
}

function Install-NewInstallation {
    param([string]$Source, [string]$Destination)
    if (-not $Source) {
        throw "Aucune source trouvee. Lancez GalliJobs_Search_INSTALL.exe depuis le dossier du projet (a cote de JobAggregator), ou indiquez -SourceZip ou -RepoUrl."
    }
    if ([string]::IsNullOrWhiteSpace($Destination)) {
        throw "Aucun dossier d'installation indique."
    }
    if (-not (Test-SafeTarget $Destination)) {
        throw "Dossier d'installation refuse : $Destination"
    }

    $sourceFull = [IO.Path]::GetFullPath($Source).TrimEnd('\')
    $destFull = [IO.Path]::GetFullPath($Destination).TrimEnd('\')
    if ($destFull.StartsWith($sourceFull + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Choisissez un dossier d'installation hors du dossier source."
    }

    $inPlace = ($destFull -eq $sourceFull)
    if (-not $inPlace -and (Test-Path -LiteralPath $Destination)) {
        $items = @(Get-ChildItem -LiteralPath $Destination -Force -ErrorAction SilentlyContinue)
        if ($items.Count -gt 0 -and -not $Force) {
            if ($Silent) {
                throw "Le dossier $Destination n'est pas vide. Utilisez -Force pour installer malgre tout."
            }
            if (-not (Read-YesNo "Le dossier $Destination n'est pas vide. Continuer ?" $false)) {
                Write-Warn "Installation annulee."
                return
            }
        }
    }

    if ($ImportData -and $NoData) {
        throw "Les options -ImportData et -NoData sont incompatibles."
    }
    # Par defaut, une installation neuve reste propre : aucun profil, historique,
    # webhook ou cookie local n'est copie. -ImportData (ou la reponse Oui)
    # importe explicitement les donnees d'une installation existante.
    $importExistingData = $false
    if ($ImportData -and -not $inPlace) {
        $importExistingData = $true
    } elseif (-not $inPlace -and -not $NoData -and -not $Silent -and
              (Test-Path -LiteralPath (Join-Path $Source "JobAggregator\data"))) {
        $importExistingData = Read-YesNo "Importer les donnees et reglages existants (profils, historiques, webhook, cookie) ?" $false
    }

    if ($DryRun) {
        Write-Host "[simulation] Source       : $sourceFull"
        Write-Host "[simulation] Destination  : $destFull"
        Write-Host "[simulation] Donnees      : $importExistingData"
        Write-Host "[simulation] Venv         : creation et installation des dependances"
        Write-Host "[simulation] Navigateur   : detection, sinon Chromium pour Playwright"
        return
    }

    Write-Step "Installation de $($script:Product)"
    if ($inPlace) {
        Write-Warn "Installation sur place : le dossier source est conserve tel quel."
    } else {
        New-Item -ItemType Directory -Path $Destination -Force | Out-Null
        Copy-Application $Source $Destination $importExistingData $true
    }

    $python = Resolve-Python
    Install-Dependencies $Destination $python
    Initialize-Data $Destination
    Repair-CollecteBats $Destination

    Save-InstallMarker $Destination $Source
    Save-Registry $Destination

    if (-not $NoShortcuts) {
        if ($Silent) {
            Write-Warn "Raccourcis non crees en mode -Silent (relancez sans -Silent pour les creer)."
        } else {
            New-AppShortcuts $Destination
        }
    }

    $autostart = $false
    if (-not $NoAutostart -and -not $Silent) {
        $autostart = Read-YesNo "Demarrer l'icone automatiquement a l'ouverture de session ?" $true
    }
    if ($autostart) { Enable-Autostart $Destination }

    if (-not $NoLaunch -and -not $Silent) {
        if (Read-YesNo "Lancer l'interface maintenant ?" $true) { Start-Interface $Destination }
    }

    Write-Title "Installation terminee"
    Write-Ok ("Programme installe dans : " + $Destination)
    Write-Host ""
    Write-Host "  Interface : JobAggregator\Demarrer_interface.bat"
    Write-Host "  Manuel    : Manual.html"
    Write-Host "  Gestion   : GalliJobs_Search_INSTALL.exe"
}

function Update-Installation {
    param([string]$Dir, [string]$Source)
    Write-Step "Mise a jour de $Dir"
    if ($DryRun) {
        Write-Host "[simulation] git pull si depot Git, sinon copie depuis la source."
        Write-Host "[simulation] Reinstallation des dependances et conservation des donnees."
        Write-Host "[simulation] Navigateur : detection, sinon Chromium pour Playwright."
        return
    }

    Stop-GalliJobs $Dir
    $marker = Read-InstallMarker $Dir
    $sourceToRecord = $null

    $pulled = $false
    $gitDir = Join-Path $Dir ".git"
    $git = Get-Command git -ErrorAction SilentlyContinue
    if ((Test-Path -LiteralPath $gitDir) -and $git -and $git.Source) {
        Write-Step "Recuperation des dernieres sources (git pull)..."
        & $git.Source -C $Dir pull --ff-only
        if ($LASTEXITCODE -eq 0) {
            $pulled = $true
            Write-Ok "Depot Git mis a jour."
        } else {
            Write-Warn "git pull a echoue ; copie depuis la source locale."
        }
    }

    if (-not $pulled) {
        # La source fournie peut etre l'installation elle-meme (raccourci de
        # gestion) : Resolve-InstallSource reprend le dossier enregistre.
        $Source = Resolve-InstallSource $Dir $Source $marker
        if (-not $Source) {
            throw "Aucune source locale pour la mise a jour. Lancez l'installateur depuis une copie recente du projet (dossier contenant JobAggregator), ou installez Git pour utiliser git pull."
        }
        $sourceToRecord = $Source
        Copy-Application $Source $Dir $false $false
    }

    $python = Resolve-Python
    Install-Dependencies $Dir $python
    Initialize-Data $Dir
    Repair-CollecteBats $Dir
    Save-InstallMarker $Dir $sourceToRecord
    Save-Registry $Dir

    if (-not $NoShortcuts -and -not $Silent) { New-AppShortcuts $Dir }

    if (-not $NoLaunch -and -not $Silent) {
        if (Read-YesNo "Relancer l'interface maintenant ?" $true) { Start-Interface $Dir }
    }
    Write-Title "Mise a jour terminee"
    Write-Ok ("Installation a jour : " + $Dir)
}

function Repair-Installation {
    param([string]$Dir, [string]$Source)
    Write-Step "Reparation de $Dir"
    if ($DryRun) {
        Write-Host "[simulation] Suppression et recreation du venv."
        Write-Host "[simulation] Recopie des fichiers manquants et reinstallation des dependances."
        Write-Host "[simulation] Navigateur : detection, sinon Chromium pour Playwright."
        return
    }

    Stop-GalliJobs $Dir
    $app = Join-Path $Dir "JobAggregator"
    $venv = Join-Path $app ".venv"
    $marker = Read-InstallMarker $Dir
    $Source = Resolve-InstallSource $Dir $Source $marker
    # Source et Python sont verifies avant de detruire l'environnement : un
    # echec ne doit pas laisser une installation sans venv ni fichiers.
    if (-not (Test-AppDir $Source)) {
        if (-not (Test-AppDir $Dir)) {
            throw "Fichiers du programme introuvables : lancez l'installateur depuis une copie source recente."
        }
        $Source = $null
    }
    $python = Resolve-Python
    if (Test-Path -LiteralPath $venv) {
        Write-Step "Suppression de l'environnement Python..."
        Remove-Item -LiteralPath $venv -Recurse -Force
    }
    if ($Source) {
        Copy-Application $Source $Dir $false $false
    }

    Install-Dependencies $Dir $python
    Initialize-Data $Dir
    Repair-CollecteBats $Dir
    Save-InstallMarker $Dir $Source
    Save-Registry $Dir

    if (-not $NoShortcuts -and -not $Silent) { New-AppShortcuts $Dir }

    $hasAutostart = $false
    try {
        $hasAutostart = [bool](Get-ScheduledTask -TaskName $script:InterfaceTask -ErrorAction SilentlyContinue)
    } catch { }
    if ($hasAutostart) { Enable-Autostart $Dir }

    Write-Title "Reparation terminee"
    Write-Ok ("Installation reparee : " + $Dir)
}

function Uninstall-Installation {
    param([string]$Dir)
    Write-Title "Desinstallation de $($script:Product)"
    Write-Host ("  Dossier : " + $Dir)
    $confirmed = $true
    if (-not $Silent) {
        $confirmed = Read-YesNo "Supprimer le programme et ses raccourcis ?" $false
    }
    if (-not $confirmed) {
        Write-Warn "Desinstallation annulee."
        return
    }
    if ($DryRun) {
        Write-Host "[simulation] Arret de l'interface, suppression des taches et raccourcis."
        Write-Host "[simulation] Suppression du dossier et des donnees (selon -PurgeData / -RemoveSource)."
        return
    }

    # Le dossier est verifie avant toute action : taches, raccourcis, registre
    # et donnees restent en place quand la cible est refusee.
    if (-not (Test-SafeTarget $Dir)) {
        throw "Suppression refusee pour ce dossier : $Dir"
    }

    Stop-GalliJobs $Dir
    if (-not $SkipTasks) { Remove-ScheduledTasks }
    if (-not $NoShortcuts) { Remove-AppShortcuts }

    $destFull = [IO.Path]::GetFullPath($Dir).TrimEnd('\')
    $rootFull = [IO.Path]::GetFullPath($script:Root).TrimEnd('\')
    $installMarker = Read-InstallMarker $Dir
    $sourceDir = $rootFull
    if ($installMarker -and $installMarker.source_dir) {
        $sourceDir = [IO.Path]::GetFullPath([string]$installMarker.source_dir).TrimEnd('\')
    }
    # Installation "sur place" : le dossier installe est aussi le dossier source
    # enregistre dans le marqueur.
    $inPlace = ($destFull -eq $sourceDir)
    # Une archive ZIP extraite n'est pas un depot de developpement : sans .git,
    # la desinstallation supprime le dossier entier. Un dossier versionne est
    # conserve, sauf demande explicite (-RemoveSource).
    $isGitCheckout = Test-Path -LiteralPath (Join-Path $Dir ".git")
    $removeFolder = (-not $inPlace) -or $RemoveSource -or (-not $isGitCheckout)

    $keepData = $true
    if ($PurgeData) {
        $keepData = $false
    } elseif (-not $Silent) {
        $keepData = Read-YesNo "Conserver une copie des donnees (profils, historiques, webhook, cookie) ?" $true
    }

    if ($keepData -and $removeFolder) {
        $data = Join-Path $Dir "JobAggregator\data"
        if (Test-Path -LiteralPath $data) {
            $documents = [Environment]::GetFolderPath("MyDocuments")
            $backup = Join-Path $documents ("GalliJobs Search - donnees " + (Get-Date -Format "yyyy-MM-dd HHmm"))
            Write-Step "Sauvegarde des donnees..."
            if (Invoke-Robocopy $data $backup) {
                Write-Ok ("Donnees conservees dans : " + $backup)
            } else {
                Write-Warn "La sauvegarde des donnees a echoue ; desinstallation interrompue."
                return
            }
        }
    }

    Remove-RegistryInstall

    if ($removeFolder) {
        $venv = Join-Path $Dir "JobAggregator\.venv"
        if (Test-Path -LiteralPath $venv) {
            Remove-Item -LiteralPath $venv -Recurse -Force -ErrorAction SilentlyContinue
        }
        # Windows ne supprime pas un dossier qui est le repertoire courant.
        try {
            Set-Location -LiteralPath $env:TEMP
        } catch {
            Set-Location -LiteralPath $env:SystemDrive
        }
        Write-Step "Suppression du dossier d'installation..."
        # Windows libere les fichiers avec un peu de retard (antivirus, index) :
        # on reessaie avant de declarer un reste.
        for ($attempt = 0; $attempt -lt 10; $attempt++) {
            if (-not (Test-Path -LiteralPath $Dir)) { break }
            Remove-Item -LiteralPath $Dir -Recurse -Force -ErrorAction SilentlyContinue
            if (-not (Test-Path -LiteralPath $Dir)) { break }
            Start-Sleep -Milliseconds 500
        }
        if (Test-Path -LiteralPath $Dir) {
            Write-Warn ("Dossier partiellement supprime : " + $Dir)
            Get-ChildItem -LiteralPath $Dir -Force -ErrorAction SilentlyContinue |
                Select-Object -First 8 |
                ForEach-Object { Write-Warn ("  reste : " + $_.Name) }
            Write-Warn "Fermez les programmes qui utilisent ce dossier, puis supprimez-le manuellement."
        } else {
            Write-Ok ("Dossier supprime : " + $Dir)
        }
    } else {
        $venv = Join-Path $Dir "JobAggregator\.venv"
        if (Test-Path -LiteralPath $venv) {
            Remove-Item -LiteralPath $venv -Recurse -Force -ErrorAction SilentlyContinue
        }
        $markerPath = Get-MarkerPath $Dir
        if (Test-Path -LiteralPath $markerPath) { Remove-Item -LiteralPath $markerPath -Force }
        if ($PurgeData) {
            Write-Step "Suppression des donnees et des fichiers generes..."
            foreach ($relative in @("JobAggregator\data", "JobAggregator\logs", "logdev_temp")) {
                $target = Join-Path $Dir $relative
                if (Test-Path -LiteralPath $target) {
                    Remove-Item -LiteralPath $target -Recurse -Force -ErrorAction SilentlyContinue
                }
            }
            Get-ChildItem -LiteralPath (Join-Path $Dir "JobAggregator") -Filter "Collecte_*.bat" -File -ErrorAction SilentlyContinue |
                Remove-Item -Force -ErrorAction SilentlyContinue
            Write-Warn "Installation sur place (depot Git) : code source conserve, donnees et environnement supprimes."
            Write-Warn "Pour tout supprimer : relancez avec -RemoveSource."
        } else {
            Write-Warn "Installation sur place : le code source et les donnees sont conserves."
        }
    }

    Write-Title "Desinstallation terminee"
    Write-Ok "$($script:Product) a ete desinstalle."
}

function Read-Destination {
    if (-not [string]::IsNullOrWhiteSpace($script:InstallDir)) {
        return Resolve-FullPath $script:InstallDir
    }
    if ($Silent) { return Resolve-FullPath $script:DefaultDir }

    Write-Host ""
    Write-Host ("  Dossier par defaut : " + $script:DefaultDir)
    if (Test-AppDir $script:Root) {
        Write-Host ("  Installation sur place (donnees actuelles) : " + $script:Root)
    }
    $answer = Read-Host "Dossier d'installation (Entree = defaut)"
    if ([string]::IsNullOrWhiteSpace($answer)) {
        return Resolve-FullPath $script:DefaultDir
    }
    return Resolve-FullPath $answer
}

function Invoke-Main {
    Write-Title "$($script:Product) - installation et maintenance"
    Write-Host "  Installation, mise a jour, reparation ou desinstallation."

    $installed = Get-InstalledDir
    # L'installateur telecharge par la mise a jour automatique tourne hors du
    # dossier d'installation : -InstallDir indique alors ou appliquer l'action.
    if (-not [string]::IsNullOrWhiteSpace($script:InstallDir)) {
        $explicit = Resolve-FullPath $script:InstallDir
        if ($explicit -and (Test-AppDir $explicit)) { $installed = $explicit }
    }
    $source = $null
    if ($script:Action -ne "Uninstall") {
        $source = Get-SourceRoot
    }

    if ($script:Action -eq "Menu") {
        if ($installed) {
            while ($true) {
                Show-InstallInfo $installed
                $choice = Read-Menu @(
                    "Mettre a jour",
                    "Reparer l'installation",
                    "Desinstaller",
                    "Quitter"
                ) 4
                # Un echec laisse le menu disponible ; le code de sortie final
                # signale qu'une action a echoue.
                switch ($choice) {
                    1 {
                        try { Update-Installation $installed $source }
                        catch { Write-Err $_.Exception.Message; $script:MenuFailed = $true }
                    }
                    2 {
                        try { Repair-Installation $installed $source }
                        catch { Write-Err $_.Exception.Message; $script:MenuFailed = $true }
                    }
                    3 {
                        try { Uninstall-Installation $installed }
                        catch { Write-Err $_.Exception.Message; $script:MenuFailed = $true }
                        return
                    }
                    4 { return }
                }
            }
        }

        Write-Host ""
        Write-Warn "Aucune installation de $($script:Product) n'a ete detectee."
        if (-not (Read-YesNo "Installer $($script:Product) maintenant ?" $true)) {
            Write-Warn "Installation annulee."
            return
        }
        $destination = Read-Destination
        Install-NewInstallation $source $destination
        return
    }

    switch ($script:Action) {
        "Install" {
            if ($installed) {
                Write-Warn "Une installation existe deja : mise a jour de $installed."
                Update-Installation $installed $source
            } else {
                $destination = Read-Destination
                Install-NewInstallation $source $destination
            }
        }
        "Update" {
            if (-not $installed) { throw "Aucune installation detectee : lancez d'abord une installation." }
            Update-Installation $installed $source
        }
        "Repair" {
            if (-not $installed) { throw "Aucune installation detectee : lancez d'abord une installation." }
            Repair-Installation $installed $source
        }
        "Uninstall" {
            if (-not $installed) { throw "Aucune installation detectee." }
            Uninstall-Installation $installed
        }
    }
}

$exitCode = 0
try {
    Invoke-Main
    if ($script:MenuFailed) { $exitCode = 1 }
} catch {
    Write-Err $_.Exception.Message
    Write-Host ""
    Write-Host "  Aide : README.md (section Installation) ou Manual.html." -ForegroundColor DarkGray
    $exitCode = 1
} finally {
    if ($script:TempSource -and (Test-Path -LiteralPath $script:TempSource)) {
        Remove-Item -LiteralPath $script:TempSource -Recurse -Force -ErrorAction SilentlyContinue
    }
}
exit $exitCode









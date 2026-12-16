param(
    [int]$Port = 8000,
    [switch]$Restart,
    [switch]$WhatIf
)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path

$connection = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -First 1
if (-not $connection) {
    Write-Host "Aucun serveur n'ecoute sur le port $Port."
    exit 0
}

$serverPid = [int]$connection.OwningProcess
$process = Get-CimInstance Win32_Process -Filter "ProcessId = $serverPid" -ErrorAction SilentlyContinue
if (-not $process) {
    Write-Host "Processus introuvable (PID $serverPid)."
    exit 1
}

$commandLine = [string]$process.CommandLine
$isGalliJobs = ($process.Name -in @("python.exe", "pythonw.exe")) -and (
    $commandLine -match "webapp\.py" -or $commandLine -match "tray_app\.py"
)
if (-not $isGalliJobs) {
    Write-Host "Le port $Port est occupe par un autre programme : $($process.Name)"
    Write-Host "  $commandLine"
    exit 1
}

$trayMode = $commandLine -match "tray_app\.py"

if ($WhatIf) {
    Write-Host "Arreterait $($process.Name) (PID $serverPid)."
    if ($Restart) {
        if ($trayMode) {
            Write-Host "Relancerait l'icone dans la barre des taches (pythonw tray_app.py)."
        } else {
            Write-Host "Laisserait cette console relancer python webapp.py."
        }
    }
    exit 0
}

Write-Host "Arret de $($process.Name) (PID $serverPid)..."
Stop-Process -Id $serverPid -Force -ErrorAction SilentlyContinue

$freed = $false
for ($attempt = 0; $attempt -lt 40; $attempt++) {
    Start-Sleep -Milliseconds 250
    if (-not (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) {
        $freed = $true
        break
    }
}
if (-not $freed) {
    Write-Host "Le port $Port est toujours occupe."
    exit 1
}

if (-not $trayMode -or -not $Restart) {
    # Mode console (ou arret simple) : le .bat relance python webapp.py.
    exit 0
}

# C'etait l'icone : on la relance sans fenetre, puis on ouvre l'interface.
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path -LiteralPath $pythonw)) {
    $python = (Get-Command python -ErrorAction SilentlyContinue).Source
    $pythonw = $python
    if ($python) {
        $candidate = Join-Path (Split-Path -Parent $python) "pythonw.exe"
        if (Test-Path -LiteralPath $candidate) { $pythonw = $candidate }
    }
}
if (-not $pythonw) {
    Write-Host "Python est introuvable : impossible de relancer l'icone."
    exit 1
}

Start-Process -FilePath $pythonw `
    -ArgumentList "`"$root\tray_app.py`"" `
    -WorkingDirectory $root | Out-Null

for ($attempt = 0; $attempt -lt 40; $attempt++) {
    Start-Sleep -Milliseconds 250
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
        Start-Process "http://127.0.0.1:$Port/"
        Write-Host "Interface relancee dans la barre des taches."
        exit 3
    }
}

Write-Host "L'icone a ete relancee, mais le serveur ne repond pas encore."
exit 3

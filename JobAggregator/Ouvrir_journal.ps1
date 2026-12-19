# GalliJobs Search - ouvre le journal de debogage (fichier + dossier).
# ASCII uniquement. Reutilise la fenetre du dossier si elle est deja ouverte et
# reactive celle du fichier au lieu d'en ouvrir une seconde.
param(
    [Parameter(Mandatory = $true)][string]$Path
)

$ErrorActionPreference = "Continue"
if (-not (Test-Path -LiteralPath $Path)) {
    New-Item -ItemType File -Path $Path -Force | Out-Null
}
$Path = [IO.Path]::GetFullPath($Path)
$folder = Split-Path -Parent $Path
$name = Split-Path -Leaf $Path

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class GJWin32 {
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
}
"@

$shell = New-Object -ComObject WScript.Shell

# 1. Dossier : reutilise la fenetre existante, sinon ouvre le dossier avec le
#    fichier selectionne.
$folderWindow = $null
try {
    $shellApp = New-Object -ComObject Shell.Application
    foreach ($window in $shellApp.Windows()) {
        try {
            $windowPath = [string]$window.Document.Folder.Self.Path
            if ($windowPath -and ($windowPath.TrimEnd('\') -eq $folder.TrimEnd('\'))) {
                $folderWindow = $window
                break
            }
        } catch { }
    }
} catch { }

if ($folderWindow) {
    try {
        $handle = [IntPtr]$folderWindow.HWND
        [void][GJWin32]::ShowWindow($handle, 9)
        [void][GJWin32]::SetForegroundWindow($handle)
    } catch { }
} else {
    Start-Process -FilePath "explorer.exe" -ArgumentList ('/select,"' + $Path + '"')
}

# 2. Fichier : reactive la fenetre existante, sinon ouvre le fichier. Un editeur
#    qui ne recharge pas tout seul (Notepad) est rouvert quand le journal a
#    change depuis son ouverture.
$existing = Get-Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.MainWindowTitle -and
        $_.MainWindowTitle.IndexOf($name, [StringComparison]::OrdinalIgnoreCase) -ge 0
    } |
    Select-Object -First 1

if ($existing) {
    [void]$shell.AppActivate($existing.Id)
    try {
        $edited = (Get-Item -LiteralPath $Path).LastWriteTime
        if ($existing.ProcessName -eq "notepad" -and $existing.StartTime -lt $edited) {
            [void]$existing.CloseMainWindow()
            Start-Sleep -Milliseconds 600
            Start-Process -FilePath $Path
        }
    } catch { }
} else {
    Start-Process -FilePath $Path
}

Start-Sleep -Milliseconds 200
exit 0

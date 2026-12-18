' Lance un script de collecte sans afficher de fenetre.
' Usage : wscript.exe Lancer_collecte_cachee.vbs "C:\...\Collecte_<profil>.bat"
' Le .bat garde sa console (sortie redirigee vers le journal) mais la fenetre
' est cachee ; le processus python reste visible dans le Gestionnaire des taches.
Option Explicit

Dim shell, target

If WScript.Arguments.Count < 1 Then
    WScript.Quit 2
End If

target = WScript.Arguments(0)
Set shell = CreateObject("WScript.Shell")
' 0 = fenetre cachee ; False = wscript.exe rend la main tout de suite.
shell.Run """" & target & """", 0, False

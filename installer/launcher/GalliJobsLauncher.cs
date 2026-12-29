using System;
using System.Diagnostics;
using System.IO;
using System.Text;

namespace GalliJobs
{
    /// <summary>
    /// Lanceur des scripts PowerShell d'installation et de desinstallation.
    /// Le script appele depend du nom de l'executable (INSTALL / UNINSTALL) ;
    /// l'icone du raccourci correspondant est integree dans l'exe.
    /// Arguments transmis au script, message final et pause finale (sauf
    /// -Silent ou -NoPause) ; la desinstallation s'execute depuis %TEMP% et
    /// ajoute -NoPause au script, qui pose sa propre pause.
    /// </summary>
    internal static class Launcher
    {
        private static int Main(string[] args)
        {
            string exePath = System.Reflection.Assembly.GetExecutingAssembly().Location;
            string here = Path.GetDirectoryName(exePath);
            string exeName = Path.GetFileNameWithoutExtension(exePath);
            bool uninstall = exeName.IndexOf("UNINSTALL", StringComparison.OrdinalIgnoreCase) >= 0;
            string scriptName = uninstall
                ? "GalliJobs_Search_UNINSTALL.ps1"
                : "GalliJobs_Search_INSTALL.ps1";

            // Dans le depot source les scripts vivent dans installer/, dans une
            // installation ils sont a la racine, a cote de cet executable.
            string script = Path.Combine(Path.Combine(here, "installer"), scriptName);
            if (!File.Exists(script)) { script = Path.Combine(here, scriptName); }
            if (!File.Exists(script))
            {
                Console.WriteLine("Script introuvable : " + scriptName);
                Console.WriteLine("Lancez ce fichier depuis le dossier du programme (a cote de JobAggregator).");
                if (!HasSwitch(args, "-Silent") && !HasSwitch(args, "-NoPause")) { Pause(); }
                return 1;
            }

            bool quiet = HasSwitch(args, "-NoPause") || HasSwitch(args, "-Silent");
            StringBuilder arguments = new StringBuilder("-NoProfile -ExecutionPolicy Bypass -File ");
            arguments.Append(Quote(script));
            foreach (string arg in args) { arguments.Append(' ').Append(Quote(arg)); }
            if (uninstall && !HasSwitch(args, "-NoPause") && !HasSwitch(args, "-Silent"))
            {
                // Le script de desinstallation pose sa propre pause : le
                // lanceur s'en charge a la fin, comme le faisait le .bat.
                arguments.Append(" -NoPause");
            }

            string powershell = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.System),
                @"WindowsPowerShell\v1.0\powershell.exe");
            if (!File.Exists(powershell)) { powershell = "powershell.exe"; }

            ProcessStartInfo info = new ProcessStartInfo();
            info.FileName = powershell;
            info.Arguments = arguments.ToString();
            info.UseShellExecute = false;
            // Desinstallation : quitter le dossier installe pour pouvoir le
            // supprimer (le .bat faisait cd /d "%TEMP%").
            info.WorkingDirectory = uninstall ? Path.GetTempPath() : here;

            int code;
            try
            {
                using (Process process = Process.Start(info))
                {
                    process.WaitForExit();
                    code = process.ExitCode;
                }
            }
            catch (Exception error)
            {
                Console.WriteLine("Lancement impossible : " + error.Message);
                if (!quiet) { Pause(); }
                return 1;
            }

            Console.WriteLine();
            Console.WriteLine(code == 0 ? "Termine." : "Echec de l'operation (code " + code + ").");
            Console.WriteLine();
            if (!quiet) { Pause(); }
            return code;
        }

        private static bool HasSwitch(string[] args, string name)
        {
            foreach (string arg in args)
            {
                if (string.Equals(arg, name, StringComparison.OrdinalIgnoreCase)) { return true; }
            }
            return false;
        }

        private static string Quote(string value)
        {
            if (value.Length == 0) { return "\"\""; }
            if (value.IndexOfAny(new char[] { ' ', '\t', '"' }) < 0) { return value; }
            return "\"" + value.Replace("\"", "\\\"") + "\"";
        }

        private static void Pause()
        {
            Console.Write("Appuyez sur une touche pour continuer...");
            try { Console.ReadKey(true); } catch (InvalidOperationException) { }
        }
    }
}

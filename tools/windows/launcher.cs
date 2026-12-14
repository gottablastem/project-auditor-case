// Fixed, per-user desktop entry point. No package installer, network or PATH lookup.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Project Auditor")]
[assembly: AssemblyProduct("Project Auditor")]
[assembly: AssemblyVersion("@VERSION@.0")]

internal static class ProjectAuditor {
    [STAThread]
    static int Main(string[] args) {
        bool smoke = args.Length == 1 && args[0] == "--smoke-test";
        if (!smoke && args.Length != 0) return 2;
        try {
            string root = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "runtime");
            string executable = Path.Combine(root, smoke ? "python.exe" : "pythonw.exe");
            if (!File.Exists(executable) || !File.Exists(Path.Combine(root, "python314._pth")) ||
                !File.Exists(Path.Combine(root, "site-packages", "project_auditor", "desktop.py")))
                throw new FileNotFoundException();
            var info = new ProcessStartInfo(executable,
                "-I -B -m project_auditor" + (smoke ? " --smoke-test" : ""));
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.WorkingDirectory = root;
            info.EnvironmentVariables.Clear();
            foreach (string key in new string[] {
                "SystemRoot", "SystemDrive", "WINDIR", "COMSPEC", "TEMP", "TMP",
                "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "PROGRAMFILES",
                "PROGRAMFILES(X86)", "HOMEDRIVE", "HOMEPATH", "USERNAME", "USERDOMAIN",
                "NUMBER_OF_PROCESSORS", "PROJECT_AUDITOR_RESTRICTED"
            }) {
                string value = Environment.GetEnvironmentVariable(key);
                if (value != null) info.EnvironmentVariables[key] = value;
            }
            info.EnvironmentVariables["PATH"] = Environment.SystemDirectory;
            if (smoke) info.EnvironmentVariables["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu";
            using (Process child = Process.Start(info)) {
                if (child == null) throw new InvalidOperationException();
                if (smoke) { child.WaitForExit(); return child.ExitCode; }
                if (child.WaitForExit(2500) && child.ExitCode != 0)
                    throw new InvalidOperationException();
                return 0;
            }
        } catch (Exception) {
            if (!smoke) {
                bool ru = System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ru";
                MessageBox.Show(ru
                    ? "Не удалось запустить приложение. Проверьте установку Project Auditor."
                    : "Could not start the app. Check your Project Auditor installation.",
                    "Project Auditor", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            return 1;
        }
    }
}

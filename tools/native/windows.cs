// Project Auditor launcher for Windows x64, built with the OS .NET Framework.
// No shell commands, registry writes, elevated helper, background service or updater.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Windows.Forms;

[assembly: AssemblyTitle("Project Auditor")]
[assembly: AssemblyProduct("Project Auditor")]
[assembly: AssemblyVersion("3.0.4.0")]

internal static class ProjectAuditor {
    const string Title = "Project Auditor 3.0.4";
    const string WheelHash = "@WHEEL@";
    static readonly string[,] Items = {
        { "Wheel", "project_auditor-3.0.4-py3-none-any.whl", WheelHash },
        { "Bootstrap", "prepare.py", "@BOOTSTRAP@" },
        { "Notice", "NOTICE.txt", "@NOTICE@" },
        { "Legal", "LICENSE", "@LEGAL@" },
        { "FontLicense", "OFL", "@FONTLICENSE@" }
    };

    static void Message(string text) {
        MessageBox.Show(text, Title, MessageBoxButtons.OK, MessageBoxIcon.Information);
    }

    static bool Confirm(string text) {
        return MessageBox.Show(text, Title, MessageBoxButtons.YesNo,
            MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
    }

    static string Hash(Stream stream) {
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
    }

    static bool Valid(string folder) {
        Assembly binary = Assembly.GetExecutingAssembly();
        if (binary.GetManifestResourceNames().Length != Items.GetLength(0)) return false;
        for (int i = 0; i < Items.GetLength(0); i++) {
            using (Stream input = folder == null ?
                   binary.GetManifestResourceStream(Items[i,0]) :
                   File.OpenRead(Path.Combine(folder, Items[i,1]))) {
                if (input == null || Hash(input) != Items[i,2]) return false;
            }
        }
        return true;
    }

    static void Install(string location, string folder, string target) {
        if (Directory.Exists(folder)) {
            Message("A copy already exists. Open the installed app or inspect the version folder first:\n" + folder);
            return;
        }
        if (!Confirm("Install only the app launcher, project wheel and notices for this user?\n\n" +
            folder + "\n\nNo downloads. The app needs separately installed 64-bit Python " +
            "3.12-3.14 and an optional online setup before first use. Internal testing only."))
            return;
        Directory.CreateDirectory(folder);
        for (int i = 0; i < Items.GetLength(0); i++) {
            using (Stream input = Assembly.GetExecutingAssembly().GetManifestResourceStream(Items[i,0]))
            using (Stream output = new FileStream(Path.Combine(folder, Items[i,1]), FileMode.CreateNew))
                input.CopyTo(output);
        }
        if (!Valid(folder)) throw new InvalidDataException();
        File.Copy(location, target, false);
        string menu = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
        if (!String.IsNullOrEmpty(menu)) {
            string path = Path.Combine(menu, Title + ".lnk");
            try {
                if (!File.Exists(path)) {
                    dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
                    dynamic shortcut = shell.CreateShortcut(path);
                    shortcut.TargetPath = target;
                    shortcut.WorkingDirectory = folder;
                    shortcut.Save();
                }
            } catch (Exception) {
                // A managed device may disable shortcuts. Always show the install location.
                Message("The Start menu shortcut could not be created.");
            }
        }
        Message("Files installed. Read NOTICE.txt, then open the installed launcher:\n" + target);
    }

    static int Run(string python, string arguments, string directory, bool wait, bool console) {
        var info = new ProcessStartInfo(python, arguments);
        info.WorkingDirectory = directory;
        info.UseShellExecute = false;
        info.CreateNoWindow = !console;
        info.EnvironmentVariables.Clear();
        foreach (string key in new string[] {
            "SystemRoot", "SystemDrive", "WINDIR", "COMSPEC", "TEMP", "TMP", "USERPROFILE",
            "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
            "HOMEDRIVE", "HOMEPATH", "USERNAME", "USERDOMAIN", "NUMBER_OF_PROCESSORS"
        }) {
            string value = Environment.GetEnvironmentVariable(key);
            if (value != null) info.EnvironmentVariables[key] = value;
        }
        info.EnvironmentVariables["PATH"] = Environment.SystemDirectory;
        if (wait && !console && Environment.GetEnvironmentVariable("QT_QPA_PLATFORM") == "offscreen")
            info.EnvironmentVariables["QT_QPA_PLATFORM"] = "offscreen";
        using (Process child = Process.Start(info)) {
            if (!wait) return 0;
            child.WaitForExit();
            return child.ExitCode;
        }
    }

    static int Launch(string runtime, bool smoke) {
        string python = Path.Combine(runtime, "Scripts", smoke ? "python.exe" : "pythonw.exe");
        if (!File.Exists(Path.Combine(runtime, "pyvenv.cfg")) || !File.Exists(python) ||
            !Directory.Exists(Path.Combine(runtime, "Lib", "site-packages", "project_auditor-3.0.4.dist-info")))
            throw new InvalidDataException();
        return Run(python, "-I -m project_auditor" + (smoke ? " --smoke-test" : ""), runtime, smoke, false);
    }

    [STAThread]
    static int Main(string[] args) {
        try {
            if (!Valid(null)) throw new InvalidDataException();
            // Non-interactive checks never install files or invoke pip.
            if (args.Length == 1 && args[0] == "--verify") return 0;
            if (args.Length == 2 && args[0] == "--smoke-test" &&
                Path.IsPathRooted(args[1]) && !args[1].StartsWith(@"\\"))
                return Launch(Path.GetFullPath(args[1]), true);
            if (args.Length != 0) return 2;
            if (new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator)) {
                Message("Run as a standard user, not as administrator.");
                return 3;
            }
            string home = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (!Path.IsPathRooted(home)) throw new IOException();
            string folder = Path.Combine(home, "Programs", "Project Auditor", "3.0.4");
            string target = Path.Combine(folder, "Project Auditor.exe");
            string location = Assembly.GetExecutingAssembly().Location;
            if (!String.Equals(location, target, StringComparison.OrdinalIgnoreCase)) {
                Install(location, folder, target);
                return 0;
            }
            if (!Valid(folder)) throw new InvalidDataException();
            string runtime = Path.Combine(home, "Project Auditor", "Runtime", "3.0.4");
            if (!Directory.Exists(runtime)) {
                using (var picker = new OpenFileDialog()) {
                    picker.Title = "Choose your trusted 64-bit CPython 3.12-3.14 from python.org";
                    picker.Filter = "Python interpreter (python.exe)|python.exe";
                    picker.RestoreDirectory = true;
                    if (picker.ShowDialog() != DialogResult.OK) return 0;
                    if (!String.Equals(Path.GetFileName(picker.FileName), "python.exe",
                        StringComparison.OrdinalIgnoreCase) || picker.FileName.StartsWith(@"\\"))
                        throw new InvalidDataException();
                    if (!Confirm("Use this Python to create the private environment?\n" + picker.FileName +
                        "\n\nDownload the dependencies from PyPI, including Qt and WebEngine, now? " +
                        "PyPI receives package requests and your IP address. No project data is sent. " +
                        "Allow several GB of disk space. Read NOTICE.txt for terms. Choose No to cancel.")) return 0;
                    int result = Run(picker.FileName, "-I -S prepare.py --install-from-pypi \"" + runtime + "\"",
                        folder, true, true);
                    if (result != 0) {
                        Message(result == 4 ? "Use a standard non-admin 64-bit CPython 3.12-3.14." :
                            "Setup failed. Check network, compatible Python and free space. See NOTICE.txt.");
                        return result;
                    }
                }
            }
            if (File.ReadAllText(Path.Combine(runtime, "installed.sha256")) != WheelHash)
                throw new InvalidDataException();
            return Launch(runtime, false);
        } catch (Exception) {
            if (args.Length == 0) Message("Files are missing, changed or inaccessible. See NOTICE.txt.");
            return 1;
        }
    }
}

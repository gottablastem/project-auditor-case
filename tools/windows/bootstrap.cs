// Runs inside Setup's private staging directory only. No network, pip or PATH lookup.
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Security.Cryptography;

internal static class PrepareRuntime {
    static void Check(Stream file, string expected) {
        using (var sha = SHA256.Create()) {
            string digest = BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "").ToLowerInvariant();
            if (digest != expected) throw new InvalidDataException();
        }
    }

    static void Unpack(string root, string dest) {
        // This exact python.org embedded archive contains only flat filenames.
        if (Directory.Exists(dest)) throw new InvalidDataException();
        using (var input = File.OpenRead(Path.Combine(root, "@CPYTHON@"))) {
            Check(input, "@CPYTHON_HASH@");
            input.Position = 0;
            Directory.CreateDirectory(dest);
            using (var archive = new ZipArchive(input, ZipArchiveMode.Read)) {
                foreach (var member in archive.Entries) {
                    if (member.FullName != member.Name || member.Name.Length == 0 ||
                        member.Name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0)
                        throw new InvalidDataException();
                    using (var stream = member.Open())
                    using (var output = new FileStream(Path.Combine(dest, member.Name), FileMode.CreateNew))
                        stream.CopyTo(output);
                }
            }
        }
    }

    static int Main(string[] args) {
        if (args.Length != 1 || args[0] != "--prepare-approved") return 2;
        try {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string dest = Path.Combine(root, "interpreter");
            using (Stream helper = File.OpenRead(Path.Combine(root, "bundle.py")))
            using (Stream lockfile = File.OpenRead(Path.Combine(root, "windows-inputs.json")))
            using (Stream wheel = File.OpenRead(Path.Combine(root, "@WHEEL@"))) {
                Check(helper, "@BUNDLE_HASH@");
                Check(lockfile, "@LOCK_HASH@");
                Check(wheel, "@WHEEL_HASH@");
                Unpack(root, dest);
                var info = new ProcessStartInfo(Path.Combine(dest, "python.exe"),
                    "-I -S -B bundle.py --wheel @WHEEL@ --output payload --cache . --local-only");
                info.UseShellExecute = false;
                info.CreateNoWindow = true;
                info.WorkingDirectory = root;
                info.EnvironmentVariables.Clear();
                foreach (string key in new string[] {
                    "SystemRoot", "SystemDrive", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA"
                }) {
                    string value = Environment.GetEnvironmentVariable(key);
                    if (value != null) info.EnvironmentVariables[key] = value;
                }
                info.EnvironmentVariables["PATH"] = Environment.SystemDirectory;
                using (Process child = Process.Start(info)) {
                    child.WaitForExit();
                    return child.ExitCode;
                }
            }
        } catch (Exception) {
            return 1;
        }
    }
}

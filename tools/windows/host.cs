// Windows x64 GUI host. Use the system .NET Framework and the private CPython
// runtime downloaded by Setup. Do not start a second process for the UI.
using System;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;

[assembly: AssemblyTitle("Project Auditor")]
[assembly: AssemblyProduct("Project Auditor")]
[assembly: AssemblyVersion("@VERSION@.0")]
[assembly: AssemblyFileVersion("@VERSION@.0")]

internal static class ProjectAuditor {
    const uint SearchDllDirectory = 0x100, SearchUserDirectories = 0x400, SearchSystem32 = 0x800;

    [DllImport("kernel32.dll", ExactSpelling = true)]
    static extern bool SetDefaultDllDirectories(uint flags);
    [DllImport("kernel32.dll", ExactSpelling = true, CharSet = CharSet.Unicode)]
    static extern IntPtr AddDllDirectory(string directory);
    [DllImport("kernel32.dll", ExactSpelling = true, CharSet = CharSet.Unicode)]
    static extern IntPtr LoadLibraryExW(string path, IntPtr reserved, uint flags);
    [DllImport("kernel32.dll", ExactSpelling = true, CharSet = CharSet.Ansi)]
    static extern IntPtr GetProcAddress(IntPtr module, string name);
    [DllImport("user32.dll", ExactSpelling = true, CharSet = CharSet.Unicode)]
    static extern int MessageBoxW(IntPtr owner, string message, string title, uint type);

    // Opaque CPython 3.14 initialization API. Option names are ASCII; paths
    // and argv are explicitly encoded in UTF-8, even on legacy code pages.
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate IntPtr Create();
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate void Release(IntPtr config);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate int SetInt(IntPtr config, string key, long value);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate int SetString(IntPtr config, string key, byte[] value);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate int SetList(IntPtr config, string key, UIntPtr count, [In] IntPtr[] values);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate int Initialize(IntPtr config);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate int RunMain();

    static T Bind<T>(IntPtr module, string name) where T : class {
        IntPtr address = GetProcAddress(module, name);
        if (address == IntPtr.Zero) throw new EntryPointNotFoundException();
        return (T)(object)Marshal.GetDelegateForFunctionPointer(address, typeof(T));
    }

    static void Check(bool ok) {
        if (!ok) throw new InvalidOperationException();
    }

    static byte[] Utf8(string value) {
        return new UTF8Encoding(false, true).GetBytes(value + "\0");
    }

    static void SetStrings(SetList set, IntPtr config, string key, params string[] items) {
        var values = new IntPtr[items.Length];
        try {
            for (int i = 0; i < items.Length; i++) {
                byte[] data = Utf8(items[i]);
                values[i] = Marshal.AllocHGlobal(data.Length);
                Marshal.Copy(data, 0, values[i], data.Length);
            }
            Check(set(config, key, (UIntPtr)(uint)items.Length, values) == 0);
        } finally {
            foreach (IntPtr value in values)
                if (value != IntPtr.Zero) Marshal.FreeHGlobal(value);
        }
    }

    static int RunPython(IntPtr module, string runtime, bool smoke) {
        var create = Bind<Create>(module, "PyInitConfig_Create");
        var release = Bind<Release>(module, "PyInitConfig_Free");
        var integer = Bind<SetInt>(module, "PyInitConfig_SetInt");
        var text = Bind<SetString>(module, "PyInitConfig_SetStr");
        var list = Bind<SetList>(module, "PyInitConfig_SetStrList");
        var init = Bind<Initialize>(module, "Py_InitializeFromInitConfig");
        var run = Bind<RunMain>(module, "Py_RunMain");
        IntPtr config = create();  // Isolated by default.
        Check(config != IntPtr.Zero);
        try {
            Check(integer(config, "write_bytecode", 0) == 0);
            Check(integer(config, "site_import", 0) == 0);
            Check(integer(config, "parse_argv", 0) == 0);
            Check(text(config, "home", Utf8(runtime)) == 0);
            // Document-import workers use sys.executable. Never recurse into the GUI.
            byte[] worker = Utf8(Path.Combine(runtime, "pythonw.exe"));
            Check(text(config, "program_name", worker) == 0);
            Check(text(config, "executable", worker) == 0);
            Check(text(config, "base_executable", worker) == 0);
            SetStrings(list, config, "module_search_paths", Path.Combine(runtime, "python314.zip"),
                       runtime, Path.Combine(runtime, "site-packages"));
            if (smoke) SetStrings(list, config, "argv", "-m", "--smoke-test");
            else SetStrings(list, config, "argv", "-m");
            Check(text(config, "run_module", Utf8("project_auditor")) == 0);
            Check(init(config) == 0);
        } finally {
            release(config);
        }
        return run();
    }

    static void CleanEnvironment(bool smoke) {
        string[] keep = {
            "SystemRoot", "SystemDrive", "WINDIR", "COMSPEC", "TEMP", "TMP",
            "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "PROGRAMFILES",
            "PROGRAMFILES(X86)", "HOMEDRIVE", "HOMEPATH", "USERNAME", "USERDOMAIN",
            "NUMBER_OF_PROCESSORS", "PROJECT_AUDITOR_RESTRICTED"
        };
        foreach (string key in Environment.GetEnvironmentVariables().Keys)
            if (key.Length > 0 && key[0] != '=' &&
                !Array.Exists(keep, name => string.Equals(name, key, StringComparison.OrdinalIgnoreCase)))
                Environment.SetEnvironmentVariable(key, null);
        Environment.SetEnvironmentVariable("PATH", Environment.SystemDirectory);
        if (smoke) Environment.SetEnvironmentVariable("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu");
    }

    static void CheckPath(string path, bool directory) {
        FileAttributes attributes = File.GetAttributes(path);
        Check((attributes & FileAttributes.ReparsePoint) == 0 &&
              ((attributes & FileAttributes.Directory) != 0) == directory);
    }

    static int Start(bool smoke) {
        CleanEnvironment(smoke);
        string root = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        string runtime = Path.Combine(root, "runtime");
        CheckPath(root, true);
        CheckPath(runtime, true);
        CheckPath(Path.Combine(runtime, "site-packages"), true);
        CheckPath(Path.Combine(runtime, "site-packages", "project_auditor"), true);
        foreach (string name in new[] { "python314.zip", "python314._pth", "pythonw.exe",
                                        "python314.dll", @"site-packages\project_auditor\desktop.py" })
            CheckPath(Path.Combine(runtime, name), false);
        Check(SetDefaultDllDirectories(SearchSystem32 | SearchUserDirectories));
        Check(AddDllDirectory(runtime) != IntPtr.Zero);
        Directory.SetCurrentDirectory(runtime);
        IntPtr module = LoadLibraryExW(Path.Combine(runtime, "python314.dll"), IntPtr.Zero,
                                      SearchDllDirectory | SearchSystem32);
        Check(module != IntPtr.Zero);
        return RunPython(module, runtime, smoke);
    }

    [STAThread]
    static int Main(string[] args) {
        bool smoke = args.Length == 1 && args[0] == "--smoke-test";
        if (args.Length != 0 && !smoke) return 2;
        int status;
        try { status = Start(smoke); }
        catch (Exception) { status = 1; }
        if (status != 0 && !smoke) {
            bool ru = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ru";
            MessageBoxW(IntPtr.Zero, ru ? "Не удалось запустить приложение. Проверьте установку Project Auditor."
                                        : "Could not start the app. Check your Project Auditor installation.",
                        "Project Auditor", 0x10);
        }
        return status;
    }
}

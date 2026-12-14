// Win32 x64 entry point for the installed UI. Link only Windows import libraries.
// CPython is loaded in this process from the runtime downloaded during Setup.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#include <windows.h>
#include <shellapi.h>
#include <stdint.h>

// Use one bounded scratch buffer during single-threaded startup. No CRT entry
// point, static constructors, default libraries or large buffers on the stack.
#define PATH_CAP 32768U
static WCHAR path[PATH_CAP];

static BOOL keep_key(const WCHAR *key) {
    static const WCHAR *const keep[] = {
        L"SystemRoot", L"SystemDrive", L"WINDIR", L"COMSPEC", L"TEMP", L"TMP",
        L"USERPROFILE", L"LOCALAPPDATA", L"APPDATA", L"PROGRAMDATA", L"PROGRAMFILES",
        L"PROGRAMFILES(X86)", L"HOMEDRIVE", L"HOMEPATH", L"USERNAME", L"USERDOMAIN",
        L"NUMBER_OF_PROCESSORS", L"PROJECT_AUDITOR_RESTRICTED"
    };
    for (size_t i = 0; i < ARRAYSIZE(keep); ++i)
        if (CompareStringOrdinal(key, -1, keep[i], -1, TRUE) == CSTR_EQUAL) return TRUE;
    return FALSE;
}

static BOOL clean_environment(BOOL smoke) {
    WCHAR *block = GetEnvironmentStringsW();
    if (!block) return FALSE;
    BOOL ok = TRUE;
    for (const WCHAR *item = block; *item && ok; item += lstrlenW(item) + 1) {
        if (*item == L'=') continue;  // Windows per-drive working directories.
        DWORD i = 0;
        while (i < PATH_CAP - 1 && item[i] && item[i] != L'=') {
            path[i] = item[i];
            ++i;
        }
        path[i] = 0;
        ok = item[i] == L'=' && (keep_key(path) || SetEnvironmentVariableW(path, NULL));
    }
    FreeEnvironmentStringsW(block);
    const UINT n = GetSystemDirectoryW(path, PATH_CAP);
    return ok && n && n < PATH_CAP && SetEnvironmentVariableW(L"PATH", path) &&
           (!smoke || SetEnvironmentVariableW(L"QTWEBENGINE_CHROMIUM_FLAGS", L"--disable-gpu"));
}

// Replace only the suffix of the absolute path obtained from our own image.
static BOOL suffix(DWORD offset, const WCHAR *tail) {
    while (offset < PATH_CAP) {
        WCHAR c = *tail++;
        path[offset++] = c;
        if (!c) return TRUE;
    }
    return FALSE;
}

static BOOL regular_file(DWORD offset, const WCHAR *name) {
    if (!suffix(offset, name)) return FALSE;
    DWORD attrs = GetFileAttributesW(path);
    return attrs != INVALID_FILE_ATTRIBUTES &&
           !(attrs & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT));
}

static char *utf8_path(DWORD offset, const WCHAR *tail) {
    if (!suffix(offset, tail)) return NULL;
    int n = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, path, -1, NULL, 0, NULL, NULL);
    if (n <= 0) return NULL;
    char *s = HeapAlloc(GetProcessHeap(), 0, (SIZE_T)n);
    if (s && WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, path, -1, s, n, NULL, NULL) != n) {
        HeapFree(GetProcessHeap(), 0, s);
        return NULL;
    }
    return s;
}

// Public, opaque CPython 3.14 configuration API. Bind only these exports.
typedef struct PyInitConfig *Config;
typedef Config (*Create)(void);
typedef void (*Release)(Config);
typedef int (*SetInt)(Config, const char *, int64_t);
typedef int (*SetStr)(Config, const char *, const char *);
typedef int (*SetList)(Config, const char *, size_t, char *const *);
typedef int (*Init)(Config);
typedef int (*Run)(void);

#define BIND(type, name) \
    union { FARPROC raw; type fn; } name; \
    name.raw = GetProcAddress(module, #name); \
    if (!name.raw) return 1

static int run_python(HMODULE module, DWORD offset, BOOL smoke) {
    BIND(Create, PyInitConfig_Create);
    BIND(Release, PyInitConfig_Free);
    BIND(SetInt, PyInitConfig_SetInt);
    BIND(SetStr, PyInitConfig_SetStr);
    BIND(SetList, PyInitConfig_SetStrList);
    BIND(Init, Py_InitializeFromInitConfig);
    BIND(Run, Py_RunMain);

    Config cfg = PyInitConfig_Create.fn();  // Isolated by default.
    if (!cfg) return 1;
    static char *args[] = {"-m", "--smoke-test"};
    // The first three values mirror python314._pth. Keep sys.executable
    // pointing at the real interpreter for the document import subprocess.
    // Single startup on the GUI thread. Keep addressable scratch storage
    // out of the stack frame; do not add a runtime security-cookie shim.
    static char *files[4];
    files[0] = utf8_path(offset, L"\\python314.zip");
    files[1] = utf8_path(offset, L"");
    files[2] = utf8_path(offset, L"\\site-packages");
    files[3] = utf8_path(offset, L"\\pythonw.exe");
    BOOL ready = files[0] && files[1] && files[2] && files[3] &&
        PyInitConfig_SetInt.fn(cfg, "write_bytecode", 0) == 0 &&
        PyInitConfig_SetInt.fn(cfg, "site_import", 0) == 0 &&
        PyInitConfig_SetInt.fn(cfg, "parse_argv", 0) == 0 &&
        PyInitConfig_SetStr.fn(cfg, "home", files[1]) == 0 &&
        PyInitConfig_SetStr.fn(cfg, "program_name", files[3]) == 0 &&
        PyInitConfig_SetStr.fn(cfg, "executable", files[3]) == 0 &&
        PyInitConfig_SetStr.fn(cfg, "base_executable", files[3]) == 0 &&
        PyInitConfig_SetStrList.fn(cfg, "module_search_paths", 3, files) == 0 &&
        PyInitConfig_SetStrList.fn(cfg, "argv", smoke ? 2 : 1, args) == 0 &&
        PyInitConfig_SetStr.fn(cfg, "run_module", "project_auditor") == 0 &&
        Py_InitializeFromInitConfig.fn(cfg) == 0;
    PyInitConfig_Free.fn(cfg);
    for (size_t i = 0; i < ARRAYSIZE(files); ++i) {
        if (files[i]) HeapFree(GetProcessHeap(), 0, files[i]);
        files[i] = NULL;
    }
    return ready ? Py_RunMain.fn() : 1;
}

static int start(BOOL smoke) {
    if (!clean_environment(smoke)) return 1;
    DWORD n = GetModuleFileNameW(NULL, path, PATH_CAP);
    if (!n || n >= PATH_CAP) return 1;
    while (n && path[n - 1] != L'\\') --n;
    if (!n || !suffix(n, L"runtime")) return 1;
    n = (DWORD)lstrlenW(path);
    if ((GetFileAttributesW(path) & FILE_ATTRIBUTE_REPARSE_POINT) ||
        !SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32 | LOAD_LIBRARY_SEARCH_USER_DIRS) ||
        !AddDllDirectory(path) || !SetCurrentDirectoryW(path)) return 1;
    if (!regular_file(n, L"\\python314.zip") || !regular_file(n, L"\\python314._pth") ||
        !regular_file(n, L"\\pythonw.exe") ||
        !regular_file(n, L"\\site-packages\\project_auditor\\desktop.py") ||
        !regular_file(n, L"\\python314.dll")) return 1;
    HMODULE module = LoadLibraryExW(path, NULL,
        LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    return module ? run_python(module, n, smoke) : 1;
}

void WINAPI StartAuditor(void) {
    static int argc;
    WCHAR **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) ExitProcess(2);
    const BOOL smoke = argc == 2 &&
        CompareStringOrdinal(argv[1], -1, L"--smoke-test", -1, FALSE) == CSTR_EQUAL;
    LocalFree(argv);
    if (argc != 1 && !smoke) ExitProcess(2);
    int status = start(smoke);
    if (status && !smoke) {
        BOOL ru = PRIMARYLANGID(GetUserDefaultUILanguage()) == LANG_RUSSIAN;
        MessageBoxW(NULL, ru ? L"Не удалось запустить приложение. Проверьте установку Project Auditor."
                             : L"Could not start the app. Check your Project Auditor installation.",
                    L"Project Auditor", MB_OK | MB_ICONERROR);
    }
    ExitProcess((UINT)status);
}

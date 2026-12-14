// The GUI lives in this process. CPython's executable remains the private
// interpreter so subprocesses (notably the import worker) never relaunch the GUI.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#include <windows.h>
#include <shellapi.h>
#include <cstdint>
#include <cstring>
#include <cwchar>
#include <string>

namespace {
using std::wstring;

void check(bool ok) {
    if (!ok) throw 1;
}

// Do not pass an inherited search path, plugin settings or tokens to Qt.
void cleanEnvironment(bool smoke) {
    constexpr const wchar_t* keep[] = {
        L"SystemRoot", L"SystemDrive", L"WINDIR", L"COMSPEC", L"TEMP", L"TMP",
        L"USERPROFILE", L"LOCALAPPDATA", L"APPDATA", L"PROGRAMDATA", L"PROGRAMFILES",
        L"PROGRAMFILES(X86)", L"HOMEDRIVE", L"HOMEPATH", L"USERNAME", L"USERDOMAIN",
        L"NUMBER_OF_PROCESSORS", L"PROJECT_AUDITOR_RESTRICTED"
    };
    auto block = GetEnvironmentStringsW();
    check(block != nullptr);
    for (auto item = block; *item; item += wcslen(item) + 1) {
        const auto sep = wcschr(item, L'=');
        if (!sep || sep == item) continue;  // Windows per-drive working directories.
        const wstring key(item, static_cast<size_t>(sep - item));
        bool allowed = false;
        for (auto name : keep) {
            if (_wcsicmp(key.c_str(), name) == 0) allowed = true;
        }
        if (!allowed) check(SetEnvironmentVariableW(key.c_str(), nullptr) != FALSE);
    }
    FreeEnvironmentStringsW(block);
    wchar_t system[MAX_PATH];
    const UINT length = GetSystemDirectoryW(system, MAX_PATH);
    check(length && length < MAX_PATH && SetEnvironmentVariableW(L"PATH", system));
    if (smoke)
        check(SetEnvironmentVariableW(L"QTWEBENGINE_CHROMIUM_FLAGS", L"--disable-gpu") != FALSE);
}

std::string utf8(const wstring& text) {
    const auto size = static_cast<int>(text.size());
    const int n = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, text.data(), size,
                                      nullptr, 0, nullptr, nullptr);
    check(n > 0);
    std::string result(n, '\0');
    check(WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, text.data(), size,
                              result.data(), n, nullptr, nullptr) == n);
    return result;
}

template <typename T> T symbol(HMODULE module, const char* name) {
    const auto address = GetProcAddress(module, name);
    check(address != nullptr);
    T entry;
    static_assert(sizeof(entry) == sizeof(address));
    std::memcpy(&entry, &address, sizeof(entry));
    return entry;
}

// Public CPython 3.14 PyInitConfig API. Opaque handles avoid layout assumptions
// and allow the official embedded distribution to stay byte-for-byte unchanged.
struct PyInitConfig;
int runPython(HMODULE module, const std::string& home, bool smoke) {
    using Config = PyInitConfig*;
    const auto create = symbol<Config (*)()>(module, "PyInitConfig_Create");
    const auto release = symbol<void (*)(Config)>(module, "PyInitConfig_Free");
    const auto setInt = symbol<int (*)(Config, const char*, int64_t)>(module, "PyInitConfig_SetInt");
    const auto setStr = symbol<int (*)(Config, const char*, const char*)>(module, "PyInitConfig_SetStr");
    const auto setList = symbol<int (*)(Config, const char*, size_t, char* const*)>(
        module, "PyInitConfig_SetStrList");
    const auto initialize = symbol<int (*)(Config)>(module, "Py_InitializeFromInitConfig");
    const auto run = symbol<int (*)()>(module, "Py_RunMain");

    const auto python = home + "\\pythonw.exe";
    std::string archive = home + "\\python314.zip", root = home, packages = home + "\\site-packages";
    char* paths[] = {archive.data(), root.data(), packages.data()};
    char option[] = "-m", test[] = "--smoke-test";
    char* args[] = {option, test};
    Config cfg = create();  // Isolated by default; do not parse interpreter switches.
    check(cfg != nullptr);
    const bool ready =
        setInt(cfg, "write_bytecode", 0) == 0 &&
        setInt(cfg, "site_import", 0) == 0 &&
        setInt(cfg, "parse_argv", 0) == 0 &&
        setStr(cfg, "home", home.c_str()) == 0 &&
        setStr(cfg, "program_name", python.c_str()) == 0 &&
        setStr(cfg, "executable", python.c_str()) == 0 &&
        setStr(cfg, "base_executable", python.c_str()) == 0 &&
        setList(cfg, "module_search_paths", 3, paths) == 0 &&
        setList(cfg, "argv", smoke ? 2 : 1, args) == 0 &&
        setStr(cfg, "run_module", "project_auditor") == 0 &&
        initialize(cfg) == 0;
    release(cfg);
    check(ready);
    return run();  // Desktop entry point sets ProjectAuditor.Desktop before Qt.
}

int start(bool smoke) {
    cleanEnvironment(smoke);
    wstring path(32768, L'\0');
    const DWORD n = GetModuleFileNameW(nullptr, path.data(), static_cast<DWORD>(path.size()));
    check(n && n < path.size());
    path.resize(n);
    const auto slash = path.rfind(L'\\');
    check(slash != wstring::npos);
    const auto root = path.substr(0, slash) + L"\\runtime";
    check(SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32 | LOAD_LIBRARY_SEARCH_USER_DIRS) != FALSE);
    check(AddDllDirectory(root.c_str()) != nullptr && SetCurrentDirectoryW(root.c_str()));
    for (auto file : {L"\\python314.dll", L"\\python314.zip", L"\\python314._pth",
                      L"\\pythonw.exe", L"\\site-packages\\project_auditor\\desktop.py"}) {
        const DWORD attrs = GetFileAttributesW((root + file).c_str());
        check(attrs != INVALID_FILE_ATTRIBUTES && !(attrs & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)));
    }
    // Load only from the verified runtime. Keep it loaded through process exit.
    const auto module = LoadLibraryExW((root + L"\\python314.dll").c_str(), nullptr,
        LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    check(module != nullptr);
    return runPython(module, utf8(root), smoke);
}
}  // namespace

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR, int) {
    int argc = 0;
    auto argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) return 2;
    const bool smoke = argc == 2 && wcscmp(argv[1], L"--smoke-test") == 0;
    LocalFree(argv);
    if (argc != 1 && !smoke) return 2;
    try {
        return start(smoke);
    } catch (...) {
        if (!smoke) {
            const bool ru = PRIMARYLANGID(GetUserDefaultUILanguage()) == LANG_RUSSIAN;
            MessageBoxW(nullptr, ru ? L"Не удалось запустить приложение. Проверьте установку Project Auditor."
                                    : L"Could not start the app. Check your Project Auditor installation.",
                        L"Project Auditor", MB_OK | MB_ICONERROR);
        }
        return 1;
    }
}

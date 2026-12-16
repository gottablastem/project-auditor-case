"""Control only the test Setup and app on a fresh disposable Windows VM.

Use the actual Inno wizard, not a silent install or synthetic setup dialog.
No keyboard/mouse injection or screen capture. A non-interactive window
station can expose native windows but does not prove a visible desktop.
"""

import ctypes as c
import hashlib
import os
import runpy
import shutil
import subprocess
import sys
import time
from ctypes import wintypes as w
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEST = Path(os.environ["LOCALAPPDATA"]) / "AuditorSetupProof306"
TEMP = TEST / "downloads"
VERSION = "3.0.6"
SETUP = TEST / "out" / f"Project-Auditor-{VERSION}-Windows-x64-Online-Setup.exe"
WHEEL = TEST / f"project_auditor-{VERSION}-py3-none-any.whl"
STATUS = TEST / "steps.txt"
KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\ProjectAuditor.Desktop.{VERSION}_is1"


def check(ok):
    if not ok:
        raise RuntimeError("Failed Windows acceptance check")


def step(label):
    # The parent relays only fixed progress labels, never text from the UI.
    with STATUS.open("a", encoding="ascii") as f:
        print(label, file=f)


def wait_for(predicate, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.15)
    raise TimeoutError


def until_exit(child):
    child.wait(timeout=45)
    check(child.returncode == 0)


def run(*command, timeout=90):
    result = subprocess.run(
        command,
        cwd=TEST,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
        check=True,
    )
    return result.stdout


def registry_present():
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            check(winreg.QueryValueEx(key, "DisplayVersion")[0] == VERSION)
            return True
    except FileNotFoundError:
        return False


class Windows:
    """Small subset of Win32 for the actual installer buttons and Qt window."""

    def __init__(self):
        self.ui = ui = c.WinDLL("user32")
        self.os = kernel = c.WinDLL("kernel32")
        self.callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        ui.GetProcessWindowStation.restype = w.HANDLE
        ui.GetUserObjectInformationW.argtypes = [
            w.HANDLE,
            c.c_int,
            w.LPVOID,
            w.DWORD,
            c.POINTER(w.DWORD),
        ]
        ui.EnumWindows.argtypes = [self.callback, w.LPARAM]
        ui.EnumChildWindows.argtypes = [w.HWND, self.callback, w.LPARAM]
        for name in ("IsWindowVisible", "IsWindowEnabled", "IsZoomed"):
            getattr(ui, name).argtypes = [w.HWND]
        ui.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
        ui.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
        ui.GetDlgItem.argtypes = [w.HWND, c.c_int]
        ui.GetDlgItem.restype = w.HWND
        ui.SendMessageTimeoutW.argtypes = [
            w.HWND,
            w.UINT,
            w.WPARAM,
            w.LPARAM,
            w.UINT,
            w.UINT,
            c.POINTER(c.c_size_t),
        ]
        ui.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        kernel.OpenProcess.restype = w.HANDLE
        kernel.QueryFullProcessImageNameW.argtypes = [
            w.HANDLE,
            w.DWORD,
            w.LPWSTR,
            c.POINTER(w.DWORD),
        ]
        kernel.CloseHandle.argtypes = [w.HANDLE]
        name = c.create_unicode_buffer(256)
        size = w.DWORD()
        check(
            ui.GetUserObjectInformationW(
                ui.GetProcessWindowStation(), 2, name, c.sizeof(name), c.byref(size)
            )
        )
        step(
            "station-interactive"
            if name.value.lower() == "winsta0"
            else "station-noninteractive"
        )

    def windows(self, owner=None):
        items = []

        @self.callback
        def append(hwnd, arg):
            items.append(hwnd)
            return True

        if owner is None:
            self.ui.EnumWindows(append, 0)
        else:
            self.ui.EnumChildWindows(owner, append, 0)
        return [hw for hw in items if self.ui.IsWindowVisible(hw)]

    def pid(self, hw):
        pid = w.DWORD()
        self.ui.GetWindowThreadProcessId(hw, c.byref(pid))
        return pid.value

    def image(self, hw):
        # PROCESS_QUERY_LIMITED_INFORMATION for the exact wizard/app window.
        handle = self.os.OpenProcess(0x1000, False, self.pid(hw))
        check(handle)
        try:
            path = c.create_unicode_buffer(32768)
            size = w.DWORD(len(path))
            check(self.os.QueryFullProcessImageNameW(handle, 0, path, c.byref(size)))
            return Path(path.value).resolve()
        finally:
            self.os.CloseHandle(handle)

    def kind(self, hw):
        name = c.create_unicode_buffer(128)
        self.ui.GetClassNameW(hw, name, len(name))
        return name.value

    def send(self, hw, message, wp=0, lp=0):
        result = c.c_size_t()
        check(
            self.ui.SendMessageTimeoutW(hw, message, wp, lp, 2, 3000, c.byref(result))
        )
        return result.value

    def text(self, hw):
        # WM_GETTEXT, marshalled by Windows across process boundaries.
        text = c.create_unicode_buffer(4096)
        self.send(hw, 0x000D, len(text), c.addressof(text))
        return text.value.replace("&", "").strip()

    def post(self, hw, msg=0x00F5):
        # BM_CLICK is posted, not sent: the button can open a modal window.
        check(self.ui.IsWindowVisible(hw) and self.ui.IsWindowEnabled(hw))
        check(self.ui.PostMessageW(hw, msg, 0, 0))

    def app_window(self, executable):
        for hw in self.windows():
            if self.kind(hw).startswith("Qt") and self.text(hw) == "Project Auditor":
                check(self.image(hw) == executable.resolve())
                return hw
        return None


class Wizard:
    def __init__(self, desktop):
        self.desktop = desktop
        self.proc = subprocess.Popen(
            [SETUP, "/LANG=english", "/NORESTART", "/SP-"],
            cwd=TEST,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        def find():
            check(self.proc.poll() is None)
            for hw in desktop.windows():
                if desktop.kind(hw) != "TWizardForm":
                    continue
                if "Project Auditor" in desktop.text(hw):
                    exe = desktop.image(hw)
                    # Inno normally starts its wizard from an extracted .tmp file.
                    check(
                        exe == SETUP
                        or exe.is_relative_to(TEMP)
                        and exe.suffix.lower() == ".tmp"
                    )
                    return hw
            return None

        self.form = wait_for(find)
        self.pid = desktop.pid(self.form)
        restrict(
            desktop.image(self.form),
            "setup" if not (TEST / "setup-go").exists() else "repeat",
        )

    def button(self, label, timeout=30):
        d = self.desktop

        def find():
            check(self.proc.poll() is None)
            if d.ui.IsWindowEnabled(self.form):
                for hw in d.windows(self.form):
                    if (
                        d.kind(hw) in {"TNewButton", "TButton", "Button"}
                        and d.text(hw) == label
                        and d.ui.IsWindowEnabled(hw)
                    ):
                        return hw
            if label == "Finish" and self.modal():
                raise RuntimeError("Installer showed an error dialog")
            return None

        return wait_for(find, timeout)

    def modal(self):
        d = self.desktop
        return next(
            (
                hw
                for hw in d.windows()
                if d.pid(hw) == self.pid
                and d.kind(hw) == "#32770"
                and d.ui.IsWindowEnabled(hw)
            ),
            None,
        )

    def dialog(self, expected, choice, *, download=False):
        d = self.desktop
        modal = wait_for(self.modal)

        def matches():
            text = " ".join(
                d.text(hw) for hw in d.windows(modal) if d.kind(hw) == "Static"
            )
            return all(value in text for value in expected)

        wait_for(matches, 5)
        if choice in (6, 7):
            # DM_GETDEFID returns the ID of the dialog's default button.
            wait_for(lambda: d.send(modal, 0x0400) == (0x534B << 16 | 7), 5)
            target = d.ui.GetDlgItem(modal, choice)
        else:
            # The conflict notice has one OK button. The control ID isn't
            # necessarily IDOK on Windows; match the actual English control.
            check(choice == 1)

            def only_ok():
                buttons = [
                    hw
                    for hw in d.windows(modal)
                    if d.kind(hw) == "Button" and d.ui.IsWindowEnabled(hw)
                ]
                if len(buttons) == 1 and d.text(buttons[0]).casefold() == "ok":
                    return buttons[0]
                return None

            target = wait_for(only_ok, 5)
        check(target and d.pid(target) == self.pid)
        if download:
            check(choice == 6 and self.pid == d.pid(self.form))
            # The earlier decline was made with outbound access blocked. Release
            # only the wizard's temporary test rules for the approved transfer.
            step("approve-download")
            wait_for(lambda: (TEST / "allow-download").is_file(), 90)
        d.post(target)
        wait_for(lambda: not d.ui.IsWindowVisible(modal))

    def finish_page(self):
        d = self.desktop
        labels = []
        choices = []
        for hw in d.windows(self.form):
            if d.kind(hw) == "TNewStaticText":
                labels.append(d.text(hw))
            if d.kind(hw) == "TNewCheckListBox" and d.ui.IsWindowEnabled(hw):
                choices.append(hw)
        text = " ".join(labels)
        check("Open Project Auditor" in text and "Start menu" in text)
        # Inno's RunList is a VCL checklist backed by a Windows listbox.
        (choice,) = choices
        check(d.send(choice, 0x018B) == 1)  # LB_GETCOUNT
        size = d.send(choice, 0x018A)  # LB_GETTEXTLEN
        check(0 < size < 256)
        item = c.create_unicode_buffer(size + 1)
        d.send(choice, 0x0189, 0, c.addressof(item))
        check(item.value.replace("&", "") == "Open Project Auditor")

    def consent(self, accept):
        self.desktop.post(self.button("Install"))
        self.dialog(
            [
                "Download and install the Project Auditor runtime?",
                "www.python.org",
                "files.pythonhosted.org",
                "SHA-256",
                "IP address",
            ],
            6 if accept else 7,
            download=accept,
        )

    def conflict(self):
        self.desktop.post(self.button("Install"))
        self.dialog(
            [
                "This installation needs a new application folder and Start menu shortcut."
            ],
            1,
        )
        # Dismissal must return to the same Ready page with no new downloads.
        self.button("Install")
        check(not any(p.suffix.lower() in {".whl", ".zip"} for p in TEMP.rglob("*")))
        self.desktop.post(self.button("Cancel"))
        modal = wait_for(lambda: self.modal() or self.proc.poll() is not None)
        if modal is not True:
            d = self.desktop
            check(d.ui.GetDlgItem(modal, 7) and d.pid(modal) == self.pid)
            d.post(d.ui.GetDlgItem(modal, 6))
        check(self.proc.wait(timeout=30) in (0, 2))


def shortcut_check(program):
    # Confirm the target and AppUserModelID before letting the shell follow it.
    os.environ["PA_CHECK_TARGET"] = str(program)
    os.environ["PA_CHECK_VERSION"] = VERSION + ".0"
    run(
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        r"""
        $ErrorActionPreference = 'Stop'
        $dir = [Environment]::GetFolderPath('Programs')
        $name = 'Project Auditor.lnk'
        $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $dir $name))
        if ($shortcut.TargetPath -ne $env:PA_CHECK_TARGET -or $shortcut.Arguments) { exit 2 }
        $version = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($env:PA_CHECK_TARGET)
        if ($version.FileDescription -ne 'Project Auditor' -or $version.ProductName -ne 'Project Auditor') { exit 4 }
        $parts = $version.FileMajorPart, $version.FileMinorPart, $version.FileBuildPart, $version.FilePrivatePart
        if (($parts -join '.') -ne $env:PA_CHECK_VERSION) { exit 5 }
        $item = (New-Object -ComObject Shell.Application).NameSpace($dir).ParseName($name)
        if ($item.ExtendedProperty('System.AppUserModel.ID') -ne 'ProjectAuditor.Desktop') { exit 3 }
        """,
    )
    del os.environ["PA_CHECK_TARGET"], os.environ["PA_CHECK_VERSION"]


def restrict(image, name):
    """Wait for the controller to verify the inner Inno binary's outbound block."""
    with (TEST / (name + "-request")).open("x", encoding="utf-8") as f:
        f.write(str(image))
    step("protect-" + name)
    wait_for(lambda: (TEST / (name + "-go")).is_file(), 100)


def remove_installation(desktop, uninstall):
    # The interactive confirmation lets the controller cover the temporary
    # uninstaller process before removal. Only act on a byte-identical copy.
    original = hashlib.sha256(uninstall.read_bytes()).digest()
    proc = subprocess.Popen(
        [uninstall, "/NORESTART"],
        cwd=TEST,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def match():
        for h in desktop.windows():
            if desktop.kind(h) != "#32770":
                continue
            if "Project Auditor" not in desktop.text(
                h
            ) or "Uninstall" not in desktop.text(h):
                continue
            image = desktop.image(h)
            if image.name.lower() == "_unins.tmp" and image.is_relative_to(TEMP):
                check(hashlib.sha256(image.read_bytes()).digest() == original)
                return h
        return None

    modal = wait_for(match)
    uninstall_window = Wizard.__new__(Wizard)
    uninstall_window.desktop = desktop
    uninstall_window.pid = desktop.pid(modal)
    restrict(desktop.image(modal), "uninstall")
    uninstall_window.dialog(
        ["completely remove Project Auditor", "all of its components"], 6
    )
    status = wait_for(uninstall_window.modal, 150)

    def confirmation():
        text = " ".join(
            desktop.text(h)
            for h in desktop.windows(status)
            if desktop.kind(h) == "Static"
        )
        if "Project Auditor" in text:
            return next(
                (
                    t
                    for t in ("was successfully removed", "uninstall complete")
                    if t in text
                ),
                None,
            )

    uninstall_window.dialog([wait_for(confirmation, 5)], 1)
    proc.wait(timeout=45)
    check(proc.returncode == 0)


def install(desktop, folder, shortcut):
    check(not folder.exists() and not shortcut.exists() and not registry_present())
    TEMP.mkdir()
    os.environ["TEMP"] = os.environ["TMP"] = str(TEMP)

    def empty():
        check(not folder.exists() and not shortcut.exists() and not registry_present())
        check(not any(p.suffix.lower() in {".whl", ".zip"} for p in TEMP.rglob("*")))

    wizard = Wizard(desktop)
    step("ready")
    empty()
    wizard.consent(False)
    wizard.button("Install")
    empty()
    step("declined")
    wizard.consent(True)
    step("consented")
    finish = wizard.button("Finish", 480)
    wizard.finish_page()
    check(registry_present() and shortcut.is_file())
    step("installed")
    # Before Finish, the private Inno staging area still contains the original
    # downloads. Check the actual installed bytes against them, not a rebuild.
    (cache,) = list(TEMP.rglob("python-3.14.11-embed-amd64.zip"))
    run(
        sys.executable,
        "-I",
        "-B",
        HERE / "verify_runtime.py",
        "--output",
        folder,
        "--cache",
        cache.parent,
        "--wheel",
        WHEEL,
        timeout=150,
    )
    check(
        (folder / "LICENSE").read_bytes() == (HERE.parents[1] / "LICENSE").read_bytes()
    )
    check((cache.parent / WHEEL.name).read_bytes() == WHEEL.read_bytes())
    step("22-archives")
    wait_for(lambda: (TEST / "post-install").is_file(), 90)
    desktop.post(finish)
    until_exit(wizard.proc)
    empty_downloads = not any(
        p.suffix.lower() in {".whl", ".zip"} for p in TEMP.rglob("*")
    )
    check(empty_downloads)


def additional_motion_probe(pythonw):
    # CI-only: no persistent settings, user preferences, broadcasts or
    # interaction with any other desktop. Never included in the installer.
    check((TEST / "disposable").read_text(encoding="ascii") == "windows-2025")
    check(not c.windll.shell32.IsUserAnAdmin())
    spi = c.windll.user32.SystemParametersInfoW
    spi.argtypes = [w.UINT, w.UINT, w.LPVOID, w.UINT]
    spi.restype = w.BOOL

    def read():
        flag = w.BOOL()
        if spi(0x1042, 0, c.byref(flag), 0):
            return bool(flag.value)
        return None

    old = read()
    if old is not False:
        return
    try:
        if not spi(0x1043, 0, 1, 0) or read() is not True:
            return
        # This extra observation never replaces the baseline or overrides
        # Chromium's media query. Some runners always report reduced motion.
        try:
            run(
                pythonw,
                "-I",
                "-B",
                HERE / "exercise_performance.py",
                TEST / "alternate.json",
                timeout=70,
            )
        except (OSError, subprocess.SubprocessError):
            return
        (TEST / "alternate-ready").touch(exist_ok=False)
    finally:
        if read() != old:
            check(spi(0x1043, 0, int(old), 0))
        check(read() == old)


def exercise():
    check(not c.windll.shell32.IsUserAnAdmin())
    check(not any(shutil.which(x) for x in ("python", "python3", "py")))
    step("basic-user")
    desktop = Windows()
    folder = (
        Path(os.environ["LOCALAPPDATA"]) / "Programs/Project Auditor Desktop" / VERSION
    )
    shortcut = (
        Path(os.environ["APPDATA"])
        / "Microsoft/Windows/Start Menu/Programs/Project Auditor.lnk"
    )
    install(desktop, folder, shortcut)
    program = folder / "ProjectAuditor.exe"
    pythonw = folder / "runtime/pythonw.exe"
    shortcut_check(program)
    time.sleep(1)
    check(not desktop.app_window(program))
    step("start-link")
    os.startfile(str(shortcut))
    window = wait_for(lambda: desktop.app_window(program), 60)
    wait_for(lambda: desktop.ui.IsZoomed(window))
    time.sleep(2)
    check(desktop.app_window(program) == window)
    check(desktop.send(window, 0x007F, 0) and desktop.send(window, 0x007F, 1))
    # Confirm that this window's actual owner hosts Python and Qt in-process.
    os.environ["PA_OWNER_PID"] = str(desktop.pid(window))
    os.environ["PA_RUNTIME"] = str(folder / "runtime")
    run(
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        r"""
        $ErrorActionPreference = 'Stop'
        $modules = (Get-Process -Id ([int]$env:PA_OWNER_PID)).Modules
        foreach ($name in 'python314.dll','Qt6Core.dll','Qt6WebEngineCore.dll') {
            $found = @($modules | Where-Object ModuleName -eq $name)
            if ($found.Count -ne 1 -or
                !$found[0].FileName.StartsWith(($env:PA_RUNTIME + '\'), [StringComparison]::OrdinalIgnoreCase)) { exit 7 }
        }
        """,
    )
    del os.environ["PA_OWNER_PID"], os.environ["PA_RUNTIME"]
    # Read-only: a Task Manager is not normally open on a hosted machine.
    # Do not open/elevate another process or enumerate unrelated applications.
    if any(desktop.kind(hw) == "TaskManagerWindow" for hw in desktop.windows()):
        (TEST / "taskmgr").touch(exist_ok=False)
    step("maximized-icons")
    desktop.post(window, 0x0010)  # WM_CLOSE, normal desktop shutdown.
    wait_for(lambda: not desktop.ui.IsWindowVisible(window))
    run(program, "--smoke-test")
    step("sample")
    # Negative control in the actual installed interpreter. Use only a port
    # already reached to retrieve the approved CPython archive.
    run(
        folder / "runtime/python.exe",
        "-I",
        "-B",
        "-c",
        "import sys,socket; s=socket.socket(); s.settimeout(8); "
        "sys.exit(0 if s.connect_ex((sys.argv[1],443)) == 10013 else 1)",
        (TEST / "origin").read_text(encoding="ascii"),
    )
    step("network-denied")
    # Test document import using pythonw and its real worker, not console Python.
    fixture = TEMP / "sample.audit"
    run(
        pythonw,
        "-I",
        "-B",
        "-c",
        r"""
from io import BytesIO
from pathlib import Path
import ctypes, sys, secrets
from docx import Document
from project_auditor import desktop
from project_auditor.import_worker import read_complex
from project_auditor.vault import seal, unseal
from project_auditor.workspace import Workspace
assert desktop.identify_process()
ptr = ctypes.c_wchar_p()
assert ctypes.windll.shell32.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(ptr)) == 0
assert ptr.value == 'ProjectAuditor.Desktop'
ctypes.windll.ole32.CoTaskMemFree(ptr)
qt = desktop.QApplication([sys.argv[0]])
desktop.configure_desktop(qt)
assert {16,20,24,32,40,48,64,96,128,256} <= {size.width() for size in qt.windowIcon().availableSizes()}
doc, stream = Document(), BytesIO()
doc.add_paragraph('Synthetic test document')
doc.save(stream)
assert b'Synthetic test' in read_complex('.docx', stream.getvalue())
demo = Workspace.pilot()
report = desktop.briefing(demo, False)
assert 'Decision' in ''.join(read_complex('.pdf', report).decode().split())
key = secrets.token_urlsafe(24)
data = seal(demo, key)
assert unseal(data, key).demo
with Path(sys.argv[1]).open('xb') as f:
    f.write(data)
""",
        fixture,
    )
    saved = fixture.read_bytes()
    check(saved.startswith(b"PAUD\x03"))
    step("parser-and-vault")
    run(
        pythonw,
        "-I",
        "-B",
        HERE / "exercise_project.py",
        TEST / "project.json",
        timeout=90,
    )
    step("project-window")
    run(
        pythonw,
        "-I",
        "-B",
        HERE / "exercise_project.py",
        TEST / "project.json",
        "--restart",
        timeout=90,
    )
    step("single-toggle")
    run(
        pythonw,
        "-I",
        "-B",
        HERE / "exercise_performance.py",
        TEST / "performance.json",
        timeout=90,
    )
    step("performance")
    additional_motion_probe(pythonw)
    step("session-checked")
    # Keep one unrelated, unregistered project inside the installation tree.
    extra = folder / "User sample.audit"
    with extra.open("xb") as f:
        f.write(saved)
    before = program.read_bytes()
    Wizard(desktop).conflict()
    check(program.read_bytes() == before and shortcut.is_file() and registry_present())
    check(extra.read_bytes() == saved and fixture.read_bytes() == saved)
    step("no-overwrite")
    remove_installation(desktop, folder / "unins000.exe")
    wait_for(
        lambda: (
            not registry_present() and not shortcut.exists() and not program.exists()
        )
    )
    check(not pythonw.exists() and not (folder / "runtime/python.exe").exists())
    check(extra.read_bytes() == saved and fixture.read_bytes() == saved)
    step("uninstalled")


if __name__ == "__main__":
    try:
        check(sys.platform == "win32" and sys.flags.isolated and len(sys.argv) == 1)
        check(
            (TEST / "disposable").read_text(encoding="ascii") == "windows-2025"
            and SETUP.is_file()
        )
        # No Actions credentials, proxies, Python locations or unrelated runner data.
        clean = runpy.run_path(str(HERE / "check_online.py"))["clean_env"]()
        os.environ.clear()
        os.environ.update(clean)
        exercise()
    except Exception as exc:  # noqa: BLE001 - never record actual dialog text or user paths
        trace = exc.__traceback__
        while (
            trace.tb_next is not None
            and trace.tb_next.tb_frame.f_code.co_filename == __file__
        ):
            if trace.tb_next.tb_frame.f_code.co_name in {"check", "run"}:
                break
            trace = trace.tb_next
        step(f"failed-{type(exc).__name__}-{trace.tb_lineno}")
        raise SystemExit(1) from None

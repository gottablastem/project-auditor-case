"""Assemble the offline test image or unpack user-fetched wheels, without networking.

Only --local-only is for end-user setup, from the original upstream downloads.
The --audit-only image is internal until redistribution clearance is complete.
"""

import argparse
import hashlib
import json
import shutil
import stat
import zipfile
from pathlib import Path, PureWindowsPath

HERE = Path(__file__).resolve().parent
LOCK_SHA = "a061b0907b262bc01f5f7aeea5ac9b1cd1a51d4c820aef569d1da01dadf7db72"
APP_VERSION = "3.0.4"
APP_SHA = "956329bf9cd170f256cd025072bc79dcb19939fc0f534f4321d74c2308d6fac2"
APP_SIZE = 563721
PTH = b"python314.zip\r\n.\r\nsite-packages\r\n"

# Imports in the shipped app plus the transitive PySide6 modules. The Windows
# WebEngine widget DLL depends on Quick even though the UI does not use QML.
BINDINGS = [
    "Core",
    "Gui",
    "Network",
    "PrintSupport",
    "WebChannel",
    "WebEngineCore",
    "WebEngineWidgets",
    "Widgets",
]
QT_LIBS = [
    *BINDINGS,
    "OpenGL",
    "Positioning",
    "Qml",
    "QmlMeta",
    "QmlModels",
    "QmlWorkerScript",
    "Quick",
    "QuickWidgets",
]
QT = {
    *(f"Qt{x}.pyd" for x in BINDINGS),
    *(f"Qt6{x}.dll" for x in QT_LIBS),
    "pyside6.abi3.dll",
    "QtWebEngineProcess.exe",
    "plugins/imageformats/qico.dll",
    "plugins/platforms/qwindows.dll",
    "plugins/styles/qmodernwindowsstyle.dll",
    "resources/icudtl.dat",
    "resources/qtwebengine_devtools_resources.pak",
    "resources/qtwebengine_resources.pak",
    "resources/qtwebengine_resources_100p.pak",
    "resources/qtwebengine_resources_200p.pak",
    "resources/v8_context_snapshot.bin",
    "translations/qtbase_ru.qm",
    "translations/qtwebengine_ru.qm",
    "translations/qtwebengine_locales/en-US.pak",
    "translations/qtwebengine_locales/ru.pak",
}
PY_FILES = {
    "__init__.py",
    "_config.py",
    "_git_pyside_version.py",
    "support/__init__.py",
    "support/deprecated.py",
}
SHIBOKEN = {
    "__init__.py",
    "_config.py",
    "_git_shiboken_module_version.py",
    "Shiboken.pyd",
    "shiboken6.abi3.dll",
}
VC = {
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
}


def selected(package, name, local):
    """No executable outside the pinned runtime and WebEngine process."""
    if package == "cpython":
        return name != "python.cat" and (local or name not in VC)
    root, _, relative = name.partition("/")
    if root.endswith(".dist-info"):
        return relative in ("METADATA", "WHEEL") or relative.lower().startswith(
            ("licenses/", "license", "licence", "notice", "copying")
        )
    if root == "PySide6":
        if relative in QT:
            return True
        return package == "pyside6-essentials" and (
            relative in PY_FILES or local and relative in VC | {"opengl32sw.dll"}
        )
    if root == "shiboken6":
        return relative in SHIBOKEN or local and relative in VC
    if package.startswith(("pyside6", "shiboken6")):
        return False
    return not name.endswith((".pyc", ".pyo", ".exe", ".pth", ".bat", ".cmd", ".ps1"))


def require(condition):
    if not condition:
        raise ValueError("Unexpected or incomplete package. Get a fresh installer.")


def add_archive(item, path, output, local, written):
    # Check and unpack from the same open stream.
    package = item["name"]
    base = "runtime/" if package == "cpython" else "runtime/site-packages/"
    with path.open("rb") as stream:
        require(path.stat().st_size == item["size"])
        require(hashlib.file_digest(stream, "sha256").hexdigest() == item["sha256"])
        with zipfile.ZipFile(stream) as archive:
            for info in archive.infolist():
                name = info.filename
                if info.is_dir() or not selected(package, name, local):
                    continue
                require(
                    not PureWindowsPath(name).anchor
                    and ":" not in name
                    and "\\" not in name
                )
                require(not any(p in {"", ".", ".."} for p in name.split("/")))
                require(not stat.S_ISLNK(info.external_attr >> 16))
                rel = base + name
                require(rel.casefold() not in written)
                dest = output / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as target:
                    if rel == "runtime/python314._pth":
                        target.write(PTH)
                    else:
                        with archive.open(info) as source:
                            shutil.copyfileobj(source, target, 1024 * 1024)
                written.add(rel.casefold())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--local-only",
        action="store_true",
        help="Private installation from the user's upstream downloads",
    )
    mode.add_argument(
        "--audit-only",
        action="store_true",
        help="Local internal review, not for redistribution",
    )
    args = parser.parse_args()
    lock = (HERE / "windows-inputs.json").read_bytes().replace(b"\r\n", b"\n")
    require(hashlib.sha256(lock).hexdigest() == LOCK_SHA)
    items = json.loads(lock)
    target = args.output
    target.mkdir(parents=True, exist_ok=True)
    require(
        not target.is_symlink()
        and not target.is_junction()
        and not any(target.iterdir())
    )
    written = set()
    for item in items:
        add_archive(item, args.cache / item["file"], target, args.local_only, written)
    add_archive(
        {"name": "project-auditor", "size": APP_SIZE, "sha256": APP_SHA},
        args.wheel,
        target,
        args.local_only,
        written,
    )
    py = target / "runtime/site-packages"
    required = [py / "PySide6" / f for f in QT | PY_FILES] + [
        py / "shiboken6" / f for f in SHIBOKEN
    ]
    required += [
        py / "project_auditor" / f
        for f in (
            "__main__.py",
            "desktop.py",
            "desktop_load.py",
            "desktop_save.py",
            "import_worker.py",
            "frontend/project-auditor.png",
            "frontend/project-auditor.ico",
        )
    ]
    required += [
        target / "runtime" / f
        for f in (
            "python.exe",
            "pythonw.exe",
            "python314.dll",
            "python314.zip",
            "python314._pth",
            "LICENSE.txt",
        )
    ]
    require(all(p.is_file() for p in required))
    notices = target / "licenses"
    notices.mkdir()
    for key, path in (
        ("CPython.txt", target / "runtime/LICENSE.txt"),
        (
            "Project-Auditor.txt",
            py / f"project_auditor-{APP_VERSION}.dist-info/licenses/LICENSE",
        ),
        ("Onest-OFL.txt", py / "project_auditor/frontend/fonts/OFL"),
    ):
        shutil.copyfile(path, notices / key)
    lines = [
        f"Project Auditor {APP_VERSION} | Windows x64",
        "Application: MIT. Onest font: SIL OFL 1.1. See licenses/.",
        "Python 3.14.11: see runtime/LICENSE.txt. Isolated search path set in python314._pth.",
        "Qt 6.12.1, PySide6 and Shiboken6: LGPL v3 option. Qt WebEngine includes Chromium.",
        "The dynamic libraries are replaceable. You may debug changes and substitute",
        "compatible builds after closing the application. Keep their paths unchanged.",
        "PySide6 and Qt DLLs: runtime/site-packages/PySide6. Shiboken: runtime/site-packages/shiboken6.",
        "https://doc.qt.io/qt-6/licensing.html",
        "https://doc.qt.io/qtforpython-6/licenses.html",
        "https://doc.qt.io/qtwebengine/qtwebengine-licensing.html",
        "License texts:",
        "https://www.gnu.org/licenses/gpl-3.0.html",
        "https://www.gnu.org/licenses/lgpl-3.0.html",
        "https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html",
        "Upstream sources for Qt, PySide6 (including Shiboken) and Qt WebEngine:",
        "https://download.qt.io/official_releases/qt/6.12/6.12.1/submodules/",
        "https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/",
        "https://download.qt.io/official_releases/qtwebengine/6.140/6.140.0/src/",
        "Python package license files are in runtime/site-packages/*dist-info/.",
        "Pinned inputs (not every optional module is installed):",
        *(f"{i['name']} {i['version']}  {i['sha256']}" for i in items),
    ]
    if not args.local_only:
        lines.append("INTERNAL REVIEW. Redistribution is not cleared.")
        (target / "AUDIT-ONLY.txt").write_text(lines[-1], encoding="utf-8")
    (target / "THIRD-PARTY-NOTICES.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()

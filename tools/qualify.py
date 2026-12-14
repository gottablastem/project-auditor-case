"""Build disposable native executables and exercise their built-in offline demo.

Run with an isolated Python environment containing the source dependencies and
PyInstaller. No installers, downloads, uploads or signable release files are made.
"""

import hashlib
import platform
import re
import subprocess
import sys
import tempfile
from importlib.metadata import distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "source"
ASSETS = {
    "frontend": [
        "app.js",
        "chart.js",
        "controls.js",
        "corporate.js",
        "fonts/OFL",
        "fonts/onest-variable.woff2",
        "index.html",
        "interactions.js",
        "motion.js",
        "performance.js",
        "preferences.js",
        "project-auditor.ico",
        "project-auditor.png",
        "style.css",
        "views.js",
    ],
    "project_auditor/sample": [
        "actuals.json",
        "brief.txt",
        "manufacturing.json",
        "project.json",
        "risks.json",
    ],
}

# Both executables share a runtime. Only the parser needs a console for its pipes.
SPEC = """
import sys
from pathlib import Path

src = Path.cwd() / "src"
graph = Analysis(
    [str(Path.cwd() / "app.py"), str(src / "project_auditor/import_worker.py")],
    pathex=[str(src)], datas=FILES,
    excludes=["pandas", "numpy", "tkinter", "pytest"],
)
modules = PYZ(graph.pure)
scripts = dict((item[0], item) for item in graph.scripts[-2:])
def program(name, script, console):
    return EXE(
        modules, graph.scripts[:-2] + [scripts[script]], [],
        name=name, console=console, exclude_binaries=True, upx=False,
        icon=str(Path.cwd() / "frontend/project-auditor.ico") if sys.platform == "win32" else None,
    )

parts = (
    program("Project Auditor", "app", False), program("AuditorParser", "import_worker", True),
    graph.binaries, graph.datas,
)
if sys.platform == "darwin":
    BUNDLE(*parts, name="Project Auditor.app", bundle_identifier="org.projectauditor.desktop",
           version="3.0.5", info_plist={"LSBackgroundOnly": False})
else:
    COLLECT(*parts, name="Project Auditor", upx=False)
"""


def assets():
    result = {Path("LICENSE"): ROOT / "LICENSE"}
    for group, files in ASSETS.items():
        base = SOURCE if group == "frontend" else SOURCE / "src"
        for name in files:
            dest = Path(group) / name
            result[dest] = base / dest
    if not all(p.is_file() and p.resolve() == p for p in result.values()):
        raise ValueError("Expected regular files for the UI, license and samples")
    return result


def notices(files):
    return sorted(
        p
        for p in files
        if p.name.upper().startswith(
            ("LICENSE", "LICENCE", "NOTICE", "COPYING", "CREDITS", "OFL")
        )
    )


def inventory(bundle):
    print("Installed packages and notice filenames counted in their metadata:")
    for dist in sorted(distributions(), key=lambda d: d.name.lower()):
        print(f"  {dist.name} {dist.version}: {len(notices(dist.files or []))}")
    files = [p for p in bundle.rglob("*") if p.is_file() and not p.is_symlink()]
    # Only module basenames and counts go into the public job log.
    qt = {
        m[1]
        for p in files
        if (
            m := re.fullmatch(
                r"(?:lib)?Qt6?([A-Z][A-Za-z0-9]*)(?:\.dll|\.so(?:\.\d+)*|\.dylib)?",
                p.name,
            )
        )
    }
    print(
        f"Frozen files: {len(files)}; notice filenames in bundle: {len(notices(files))}"
    )
    print("Qt runtime modules detected:", ", ".join(sorted(qt)))
    print("Inventory is not a license clearance. No binaries are published.")


def run(label, command, cwd, timeout):
    print(label, flush=True)
    try:
        process = subprocess.run(
            command, cwd=cwd, timeout=timeout, capture_output=True, check=False
        )
    except subprocess.TimeoutExpired:
        raise SystemExit(f"{label} timed out") from None
    if process.returncode:
        # Never echo third-party logs, local paths or environment variables.
        raise SystemExit(f"{label} failed (exit {process.returncode})")


def qualify(tmp):
    print("Platform:", platform.system(), platform.machine(), platform.python_version())
    payload = assets()
    data = [(str(p), str(dest.parent)) for dest, p in payload.items()]
    recipe = tmp / "desktop.spec"
    recipe.write_text(
        "FILES = " + repr(data) + "\n" + SPEC,
        encoding="utf-8",
    )
    out = tmp / "out"
    run(
        "Freeze desktop and parser",
        [
            sys.executable,
            "-I",
            "-m",
            "PyInstaller",
            "--workpath",
            tmp / "build",
            "--distpath",
            out,
            recipe,
        ],
        SOURCE,
        960,
    )
    if sys.platform == "darwin":
        bundle = out / "Project Auditor.app"
        resources = bundle / "Contents/Resources"
        program = bundle / "Contents/MacOS/Project Auditor"
    else:
        bundle = out / "Project Auditor"
        resources = bundle / "_internal"
        program = bundle / (
            "Project Auditor.exe" if sys.platform == "win32" else "Project Auditor"
        )
    inventory(bundle)
    for dest, origin in payload.items():
        item = resources / dest
        if not item.is_file() or item.read_bytes() != origin.read_bytes():
            raise SystemExit("Packaged resource mismatch: " + dest.as_posix())
    if not program.is_file():
        raise SystemExit("Desktop executable not found")
    print(
        "Verified 21 resources; entry SHA-256:",
        hashlib.sha256(program.read_bytes()).hexdigest(),
    )
    empty = tmp / "empty"
    empty.mkdir()
    run("Run frozen offline demo and PDF parser", [program, "--smoke-test"], empty, 120)
    print("Frozen smoke passed; temporary build will be discarded.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        qualify(Path(work).resolve())

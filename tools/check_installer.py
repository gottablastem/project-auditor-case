"""Verify the small desktop setup packages, not bundled Python/Qt distributions."""

import ast
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
WHEEL = "project_auditor-3.0.2-py3-none-any.whl"
URL = (
    "https://github.com/gottablastem/project-auditor-case/releases/download/v3.0.2/"
    + WHEEL
)
WHEEL_HASH = "93f68c96698e4698aebdabd0c99dd4ef794b21e985521bef279572d347bf5030"
WINDOWS = sys.platform == "win32"
NATIVE = ROOT / "tools/native"
NAME = "Project-Auditor-3.0.2-" + (
    "Windows-x64-Setup.exe" if WINDOWS else "macOS-arm64.dmg"
)
# Changes to the installer or its notices require rechecking the recipe.
INPUTS = {
    "LICENSE": "93929002e3868a5b2d0fe7975e6b9ed1d0297d70a574f779af8274d5780f6c5d",
    "source/frontend/fonts/OFL": "7805ccc507e6dc0c0796f1afa4f03ad413a9d302a30a24f8dbeb1aeef07a6c17",
    "source/frontend/project-auditor.png": "b0537e00ef0c884e6c895cad9020d4d27307e51f8022c45700d554ba2fc17c45",
    "tools/build_native.py": "c05f0e72ae69442c55dc3a231e9d900a7a2590541610e0ed06a0b33a8fa932ae",
    "tools/native/prepare.py": "a96599338a1d2b9b7b7284fe6b8d14153106ffb940d8c094274e841dfc2e85b6",
    "tools/native/NOTICE.txt": "24c901162aa089eae69f3c7ce5412ed609560a261e1cc3b1749795bca6ca7748",
    "tools/native/windows.cs": "bdf0d55b518b905fd4f54dc890f088e34a6a7bd7c85bd7805cc32d1264c1bf16",
    "tools/native/macos.m": "4ccfc973d5910a60a0f5024b2da0459c5b26efc73a3ea14a0f3ad52056cae9f5",
}


def require(condition, caption):
    if not condition:
        raise SystemExit(caption)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def run(label, *cmd, cwd=None, timeout=120):
    print(label, flush=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("ACTIONS_", "GITHUB_", "INPUT_", "PYTHON", "PIP_"))
    }
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, env=env, capture_output=True, timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"{label}: {type(exc).__name__}") from None
    require(not proc.returncode, f"{label}: exit {proc.returncode}")
    return proc.stdout


def wheel_for_setup(tmp):
    for name, approved in INPUTS.items():
        path = ROOT / name
        require(
            path.is_file()
            and path.resolve() == path
            and digest(path.read_bytes()) == approved,
            f"Unexpected build input: {name}",
        )
    try:
        with urlopen(URL, timeout=45) as response:
            payload = response.read(241535)
    except OSError:
        raise SystemExit("Unable to read the public release wheel") from None
    require(
        len(payload) == 241534 and digest(payload) == WHEEL_HASH, "Unexpected wheel"
    )
    wheel = tmp / WHEEL
    wheel.write_bytes(payload)
    with ZipFile(wheel) as archive:
        require(
            archive.testzip() is None and len(archive.namelist()) == 46,
            "Wheel integrity",
        )
        for filename in archive.namelist():
            if (
                filename.startswith("project_auditor-3.0.2.dist-info/")
                or filename == "project_auditor/__main__.py"
            ):
                continue
            if filename.startswith("project_auditor/frontend/"):
                path = ROOT / "source" / filename.removeprefix("project_auditor/")
            elif filename == "project_auditor/desktop.py":
                path = ROOT / "source/app.py"
            else:
                path = ROOT / "source/src" / filename
            require(
                archive.read(filename) == path.read_bytes(), "Wheel and checkout differ"
            )
    return wheel


def no_build_paths(path, tmp):
    raw = path.read_bytes()
    markers = {
        str(ROOT),
        str(tmp),
        str(Path.home()),
        "/Users/",
        "/workspace/",
        "\\Users\\",
    }
    require(
        not any(
            s.encode(enc) in raw for s in markers for enc in ("utf-8", "utf-16-le")
        ),
        "An absolute build path was found in the launcher",
    )


def verify_exe(package, resources):
    binary = package.read_bytes()
    offset = int.from_bytes(binary[60:64], "little")
    require(
        binary.startswith(b"MZ")
        and binary[offset : offset + 6] == b"PE\x00\x00\x64\x86",
        "Expected Windows x64 executable",
    )
    for attr in ('level="asInvoker"', 'uiAccess="false"'):
        require(
            any(attr.encode(enc) in binary for enc in ("utf-8", "utf-16-le")),
            "Missing standard-user manifest",
        )
    require(
        b"RSDS" not in binary
        and b".pdb" not in binary.lower()
        and ".pdb".encode("utf-16-le") not in binary.lower(),
        "Debug information found in setup executable",
    )
    # The compiler embeds the five input files as unmodified CLR resources.
    # The launcher's --verify also checks the resource count, names and hashes.
    require(
        all(binary.count(item.read_bytes()) == 1 for item in resources.values()),
        "Windows resource mismatch",
    )


def runtime_lock(tmp, wheel):
    tree = ast.parse((NATIVE / "prepare.py").read_text(encoding="utf-8"))
    literals = {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in ("RUNTIME", "HASHES")
    }
    pins, hashes = literals["RUNTIME"], literals["HASHES"]
    require(len(pins) == 20 and set(hashes) == set(pins), "Unexpected runtime lock")
    lines = []
    for pin in pins:
        require(
            re.fullmatch(r"[a-zA-Z0-9._-]+==[0-9.]+", pin)
            and hashes[pin]
            and all(re.fullmatch(r"[a-f0-9]{64}", h) for h in hashes[pin]),
            "Invalid binary dependency pin",
        )
        lines.append(pin + " " + " ".join("--hash=sha256:" + h for h in hashes[pin]))
    lines.append(wheel.resolve().as_uri() + " --hash=sha256:" + WHEEL_HASH)
    lock = tmp / "runtime.lock"
    lock.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
    return lock


def smoke(launcher, env, tmp):
    no_build_paths(launcher, tmp)
    run("Verify embedded digests", launcher, "--verify", cwd=tmp)
    run("Load the installed desktop and demo", launcher, "--smoke-test", env, cwd=tmp)


def verify_disk(package, resources, env, tmp):
    mount = tmp / "mount"
    mount.mkdir()
    run("Verify disk image", "hdiutil", "verify", package)
    run(
        "Mount read-only",
        "hdiutil",
        "attach",
        "-readonly",
        "-nobrowse",
        "-mountpoint",
        mount,
        package,
    )
    try:
        app = mount / "Project Auditor.app"
        base = app / "Contents"
        launcher = base / "MacOS/ProjectAuditor"
        files = {
            mount / "Read me.txt": resources["Notice"],
            **{base / "Resources" / item.name: item for item in resources.values()},
        }
        expected = set(files) | {
            base / "Info.plist",
            base / "_CodeSignature/CodeResources",
            base / "Resources/ProjectAuditor.icns",
            launcher,
        }
        paths = list(mount.rglob("*"))
        require(not any(p.is_symlink() for p in paths), "Unexpected link in DMG")
        require(
            {p for p in paths if not p.is_dir()} == expected, "Unexpected DMG files"
        )
        require(
            all(
                p.read_bytes() == original.read_bytes() for p, original in files.items()
            ),
            "DMG resources",
        )
        for item in expected - set(files):
            no_build_paths(item, tmp)
        run("Verify local app signature", "codesign", "--verify", "--strict", app)
        arch = run("Check macOS launcher slices", "lipo", "-archs", launcher)
        require(set(arch.split()) == {b"arm64"}, "Missing macOS architecture")
        smoke(launcher, env, tmp)
    finally:
        run("Detach disk image", "hdiutil", "detach", mount)


def verify(tmp):
    require(sys.platform in ("win32", "darwin"), "Expected Windows or macOS")
    expected = "amd64" if WINDOWS else "arm64"
    require(platform.machine().lower() == expected, "Unexpected Python architecture")
    wheel = wheel_for_setup(tmp)
    resources = {
        "Wheel": wheel,
        "Bootstrap": NATIVE / "prepare.py",
        "Notice": NATIVE / "NOTICE.txt",
        "Legal": ROOT / "LICENSE",
        "FontLicense": ROOT / "source/frontend/fonts/OFL",
    }
    out = tmp / "build"
    run(
        "Build setup package",
        sys.executable,
        "-I",
        ROOT / "tools/build_native.py",
        wheel,
        out,
        cwd=tmp,
        timeout=300,
    )
    package = out / NAME
    require(
        list(out.iterdir()) == [package]
        and package.is_file()
        and not package.is_symlink(),
        "Builder must produce exactly one setup package",
    )
    size = package.stat().st_size
    require(0 < size < (4 if WINDOWS else 12) * 1024**2, "Unexpected package size")
    original = digest(package.read_bytes())
    # This isolated installation exercises the exact release, without a silent installer mode.
    env = tmp / "test-venv"
    run("Create isolated Python", sys.executable, "-I", "-m", "venv", "--copies", env)
    python = env / ("Scripts/python.exe" if WINDOWS else "bin/python")
    run(
        "Install verified wheel and binary dependencies",
        python,
        "-I",
        "-m",
        "pip",
        "--isolated",
        "--no-cache-dir",
        "--disable-pip-version-check",
        "--no-input",
        "install",
        "--no-user",
        "--only-binary=:all:",
        "--no-deps",
        "--require-hashes",
        "--index-url",
        "https://pypi.org/simple",
        "-r",
        runtime_lock(tmp, wheel),
        cwd=tmp,
        timeout=480,
    )
    run("Validate dependencies", python, "-I", "-m", "pip", "check", cwd=tmp)
    if WINDOWS:
        verify_exe(package, resources)
        smoke(package, env, tmp)
    else:
        verify_disk(package, resources, env, tmp)
    require(digest(package.read_bytes()) == original, "Package changed after testing")
    dest = ROOT / "checked"
    dest.mkdir()
    shutil.copyfile(package, dest / NAME)
    require(digest((dest / NAME).read_bytes()) == original, "Copy changed")
    (dest / "SHA256SUMS").write_text(
        f"{original}  {NAME}\n", encoding="ascii", newline="\n"
    )
    print(f"Checked {NAME}: {size} bytes, SHA-256 {original}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        verify(Path(work).resolve())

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
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
WHEEL = "project_auditor-3.0.6-py3-none-any.whl"
WHEEL_HASH = "6a46d03e81dcacc164a08addf946c5c46555e8d1b66555f8c167a2c823dd9099"
WINDOWS = sys.platform == "win32"
NATIVE = ROOT / "tools/native"
NAME = "Project-Auditor-3.0.6-" + (
    "Windows-x64-Python-Launcher.exe" if WINDOWS else "macOS-arm64.dmg"
)
# Changes to the installer or its notices require rechecking the recipe.
INPUTS = {
    "tools/build_wheel.py": "e167fb2b029973a1ede8a7e1e614adea7b13adac95cebf5b91b20feb9eb9a7a3",
    "LICENSE": "93929002e3868a5b2d0fe7975e6b9ed1d0297d70a574f779af8274d5780f6c5d",
    "source/frontend/fonts/OFL": "7805ccc507e6dc0c0796f1afa4f03ad413a9d302a30a24f8dbeb1aeef07a6c17",
    "source/frontend/project-auditor.ico": "caaa14e886ab3174a41b1e16fa86d1500dac31b70fc1e030e5baf95dba5dedb3",
    "source/frontend/project-auditor.png": "b0537e00ef0c884e6c895cad9020d4d27307e51f8022c45700d554ba2fc17c45",
    "tools/build_native.py": "ded717e31f70107f843680452e471a68194c264711ece8571255794609590c58",
    "tools/native/prepare.py": "171eec0aef09e45b73c612d5b44df0ee6cc17f6e2466c4abfeefc016cbdbb8aa",
    "tools/native/NOTICE.txt": "f01c5d4e00092e6034b444edb2680768b22da7962d50f13d1ec7006be8089cf2",
    "tools/native/windows.cs": "dc3a378497edb7807b7eb706d87a6c8f704e7aa015d33bf85ca722afdc456bf1",
    "tools/native/macos.m": "da86b73d7fb315ee2a0b5bf7ad9b78dbb2dd63faad40fd0964e3b206681db96d",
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
            cmd, check=False, cwd=cwd, env=env, capture_output=True, timeout=timeout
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
    # Build from this exact checkout before any release is public.
    run(
        "Build desktop wheel offline",
        sys.executable,
        "-I",
        ROOT / "tools/build_wheel.py",
        tmp,
        cwd=tmp,
    )
    wheel = tmp / WHEEL
    require(
        wheel.is_file()
        and not wheel.is_symlink()
        and wheel.stat().st_size == 576069
        and digest(wheel.read_bytes()) == WHEEL_HASH,
        "Unexpected wheel",
    )
    with ZipFile(wheel) as archive:
        require(
            archive.testzip() is None and len(archive.namelist()) == 49,
            "Wheel integrity",
        )
        for filename in archive.namelist():
            if (
                filename.startswith("project_auditor-3.0.6.dist-info/")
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
    verify_windows_resources(binary, resources)


def verify_windows_resources(binary, resources):
    # The wheel also contains both license texts. Count the four separate
    # CLR resources outside the single intact wheel. --verify checks names
    # and hashes on the running launcher as well.
    wheel = resources["Wheel"].read_bytes()
    before, found, after = binary.partition(wheel)
    require(found and wheel not in after, "Missing or duplicate desktop wheel")
    for name, path in resources.items():
        if name != "Wheel":
            data = path.read_bytes()
            require(
                before.count(data) + after.count(data) == 1, "Windows resource mismatch"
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

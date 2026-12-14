"""Build per-user Windows / macOS launchers. No downloads or dependency bundling.

Use on the target OS: python tools/build_native.py /path/to/release.whl empty-dir
Only the published 3.0.2 wheel is accepted. Requires the system Windows .NET
Framework compiler/PowerShell or Apple command line developer tools.
"""

import hashlib
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

NATIVE = Path(__file__).resolve().with_name("native")
WHEEL = "project_auditor-3.0.2-py3-none-any.whl"
SHA256 = "93f68c96698e4698aebdabd0c99dd4ef794b21e985521bef279572d347bf5030"
WINDOWS = "Project-Auditor-3.0.2-Windows-x64-Setup.exe"
MACOS = "Project-Auditor-3.0.2-macOS-arm64.dmg"
RESOURCES = {
    "Wheel": WHEEL,
    "Bootstrap": "prepare.py",
    "Notice": "NOTICE.txt",
    "Legal": "LICENSE",
    "FontLicense": "OFL",
}


def run(args, cwd, timeout=180):
    # The public job should never emit system paths, installer logs or credentials.
    result = subprocess.run(
        args,
        check=False,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
    )
    if result.returncode:
        raise RuntimeError(f"{Path(args[0]).name} failed ({result.returncode})")
    return result.stdout


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def payload(wheel, stage):
    if (
        wheel.name != WHEEL
        or wheel.is_symlink()
        or not wheel.is_file()
        or wheel.stat().st_size != 241534
        or digest(wheel) != SHA256
    ):
        raise ValueError("Expected the original Project Auditor 3.0.2 desktop wheel")
    shutil.copyfile(wheel, stage / WHEEL)
    with zipfile.ZipFile(stage / WHEEL) as archive:
        for member, output in (
            ("project_auditor-3.0.2.dist-info/licenses/LICENSE", "LICENSE"),
            ("project_auditor/frontend/fonts/OFL", "OFL"),
            ("project_auditor/frontend/project-auditor.png", "icon.png"),
        ):
            (stage / output).write_bytes(archive.read(member))
    for name in ("prepare.py", "NOTICE.txt"):
        source = NATIVE / name
        if not source.is_file() or source.is_symlink():
            raise ValueError("Missing or linked resource")
        (stage / name).write_bytes(source.read_bytes().replace(b"\r\n", b"\n"))
    for name in ("windows.cs", "macos.m"):
        code = (NATIVE / name).read_text(encoding="utf-8")
        for key, file in RESOURCES.items():
            tag = f"@{key.upper()}@"
            if code.count(tag) != 1:
                raise ValueError(f"Bad digest placeholder: {tag}")
            code = code.replace(tag, digest(stage / file))
        (stage / name).write_text(code, encoding="utf-8", newline="\n")


def windows(stage):
    if struct.calcsize("P") != 8:
        raise ValueError("Use a 64-bit Windows runner")
    system = Path(os.environ["SystemRoot"])
    compiler = system / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    shell = system / "System32/WindowsPowerShell/v1.0/powershell.exe"
    run(
        [
            shell,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            r"""
        $ErrorActionPreference = 'Stop'
        $path = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
        $sig = Get-AuthenticodeSignature -LiteralPath $path
        if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') { exit 1 }
        Add-Type -AssemblyName System.Drawing
        $img = [Drawing.Image]::FromFile((Join-Path $PWD 'icon.png'))
        $bmp = [Drawing.Bitmap]::new($img, 256, 256)
        $bmp.Save((Join-Path $PWD 'small.png'), [Drawing.Imaging.ImageFormat]::Png)
        $bmp.Dispose()
        $img.Dispose()
    """,
        ],
        stage,
    )
    png = (stage / "small.png").read_bytes()
    ico = struct.pack("<HHHBBBBHHII", 0, 1, 1, 0, 0, 0, 0, 1, 32, len(png), 22) + png
    (stage / "app.ico").write_bytes(ico)
    (stage / "app.manifest").write_text(
        '<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">'
        '<trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>'
        '<requestedExecutionLevel level="asInvoker" uiAccess="false"/>'
        "</requestedPrivileges></security></trustInfo></assembly>",
        encoding="ascii",
    )
    run(
        [
            compiler,
            "/noconfig",
            "/nologo",
            "/target:winexe",
            "/platform:x64",
            "/optimize+",
            "/debug-",
            "/codepage:65001",
            "/win32icon:app.ico",
            "/win32manifest:app.manifest",
            "/out:" + WINDOWS,
            "/reference:System.dll",
            "/reference:System.Core.dll",
            "/reference:System.Windows.Forms.dll",
            "/reference:System.Security.dll",
            "/reference:Microsoft.CSharp.dll",
            "/reference:System.Drawing.dll",
            *[f"/resource:{file},{key}" for key, file in RESOURCES.items()],
            "windows.cs",
        ],
        stage,
    )
    run([stage / WINDOWS, "--verify"], stage)
    return stage / WINDOWS


def macos(stage):
    image = stage / "volume"
    contents = image / "Project Auditor.app" / "Contents"
    resources = contents / "Resources"
    executable = contents / "MacOS" / "ProjectAuditor"
    resources.mkdir(parents=True)
    executable.parent.mkdir()
    for name in RESOURCES.values():
        shutil.copyfile(stage / name, resources / name)
    shutil.copyfile(stage / "NOTICE.txt", image / "Read me.txt")
    info = {
        "CFBundleIdentifier": "org.projectauditor.launcher",
        "CFBundleDisplayName": "Project Auditor",
        "CFBundleName": "Project Auditor",
        "CFBundleIconFile": "ProjectAuditor.icns",
        "CFBundleExecutable": executable.name,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "3.0.2",
        "CFBundleVersion": "3.0.2",
        "LSMinimumSystemVersion": "14.0",
        "NSHighResolutionCapable": True,
    }
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    iconset = stage / "ProjectAuditor.iconset"
    iconset.mkdir()
    for size in (16, 32, 128, 256, 512):
        for factor, suffix in ((1, ""), (2, "@2x")):
            edge = str(size * factor)
            target = iconset / f"icon_{size}x{size}{suffix}.png"
            run(["/usr/bin/sips", "-z", edge, edge, "icon.png", "--out", target], stage)
    run(
        [
            "/usr/bin/iconutil",
            "-c",
            "icns",
            iconset,
            "-o",
            resources / "ProjectAuditor.icns",
        ],
        stage,
    )
    clang = Path(os.fsdecode(run(["/usr/bin/xcrun", "--find", "clang"], stage).strip()))
    if not clang.is_absolute():
        raise ValueError("No Apple compiler")
    run(["/usr/bin/codesign", "--verify", "-R=anchor apple", clang], stage)
    run(
        [
            "/usr/bin/xcrun",
            "--sdk",
            "macosx",
            "clang",
            "-fobjc-arc",
            "-fblocks",
            "-arch",
            "arm64",
            "-mmacosx-version-min=14.0",
            "-O2",
            "-framework",
            "AppKit",
            "-framework",
            "Foundation",
            "macos.m",
            "-o",
            executable,
        ],
        stage,
    )
    run(["/usr/bin/lipo", executable, "-verify_arch", "arm64"], stage)
    # Ad hoc signature for bundle integrity only. No signing identity or notarization.
    run(
        [
            "/usr/bin/codesign",
            "--force",
            "--sign",
            "-",
            "--timestamp=none",
            contents.parent,
        ],
        stage,
    )
    run(["/usr/bin/codesign", "--verify", "--strict", contents.parent], stage)
    run([executable, "--verify"], stage)
    run(
        [
            "/usr/bin/hdiutil",
            "create",
            "-format",
            "UDZO",
            "-fs",
            "HFS+",
            "-volname",
            "Project Auditor",
            "-srcfolder",
            image,
            MACOS,
        ],
        stage,
    )
    run(["/usr/bin/hdiutil", "verify", MACOS], stage)
    return stage / MACOS


def build(wheel, dest):
    if sys.platform not in {"darwin", "win32"}:
        raise ValueError("Run on Windows x64 or macOS")
    dest.mkdir(parents=True, exist_ok=True)
    if dest.is_symlink() or any(dest.iterdir()):
        raise ValueError("Output directory must be new or empty")
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        payload(wheel, stage)
        result = windows(stage) if sys.platform == "win32" else macos(stage)
        if result.stat().st_size > (4 if sys.platform == "win32" else 12) * 1024**2:
            raise ValueError("Unexpected installer size")
        with result.open("rb") as src, (dest / result.name).open("xb") as out:
            shutil.copyfileobj(src, out)
        print(digest(dest / result.name), result.name)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(
            "Usage: build_native.py path/to/release.whl new-output-directory"
        )
    build(Path(sys.argv[1]), Path(sys.argv[2]))

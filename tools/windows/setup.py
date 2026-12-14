"""Build a single offline Windows installer from verified local inputs.

On Windows x64, run python -I tools/windows/setup.py --offline WHEEL CACHE OUT.
Nothing is downloaded here or by the installer. The disposable build is not
a distribution clearance for the third-party runtime.
"""

import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ICO_SHA = "caaa14e886ab3174a41b1e16fa86d1500dac31b70fc1e030e5baf95dba5dedb3"
LICENSE_SHA = "93929002e3868a5b2d0fe7975e6b9ed1d0297d70a574f779af8274d5780f6c5d"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition, caption):
    if not condition:
        raise ValueError(caption)


def prepare(wheel, cache, stage):
    # The bundle verifier independently matches every runtime file to its
    # original pinned archive, before the compiler sees any of the files.
    for script, flags in (("bundle.py", ["--local-only"]), ("verify_runtime.py", [])):
        run(
            "Prepare offline files" if flags else "Verify offline files",
            [
                sys.executable,
                "-I",
                "-B",
                "-S",
                HERE / script,
                "--wheel",
                wheel,
                "--cache",
                cache,
                "--output",
                stage / "payload",
                *flags,
            ],
            stage,
        )
    notes = stage / "payload/legal"
    notes.mkdir()
    for name in ("CPYTHON-NOTICE.txt", "TERMS.txt"):
        shutil.copyfile(HERE / "legal" / name, notes / name)
    require(
        digest(stage / "payload/runtime/LICENSE.txt")
        == "935cf13e19f8c31b497d20b05d73623431a226b230c3599bc30fa3348979bc68",
        "Unexpected CPython license",
    )
    for original, name, sha in (
        (ROOT / "LICENSE", "LICENSE", LICENSE_SHA),
        (ROOT / "source/frontend/project-auditor.ico", "app.ico", ICO_SHA),
    ):
        data = original.read_bytes()
        if name == "LICENSE":
            data = data.replace(b"\r\n", b"\n")
        (stage / name).write_bytes(data)
        require(digest(stage / name) == sha, "Unexpected license or icon")
    import tomllib

    project = (ROOT / "source/pyproject.toml").read_text(encoding="utf-8")
    version = tomllib.loads(project)["project"]["version"]
    require(
        version == "3.0.5"
        and wheel.name == f"project_auditor-{version}-py3-none-any.whl",
        "Mismatch",
    )
    output = f"Project-Auditor-{version}-Windows-x64-Offline-Setup"
    header = f'#define BuildVersion "{version}"\n#define OutputName "{output}"\n'
    header += "#if PREPROCVER != 0x06070100\n#error Expected Inno Setup 6.7.1\n#endif\n"
    (stage / "desktop.iss").write_text(
        header + (HERE / "desktop.iss").read_text(encoding="utf-8"),
        encoding="utf-8-sig",
    )
    return output + ".exe"


def run(label, args, stage):
    print(label, flush=True)
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("ACTIONS_", "GITHUB_", "PIP_", "PYTHON", "INPUT_"))
    }
    child = subprocess.run(
        args,
        cwd=stage,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=420,
        env=env,
        check=False,
    )
    if child.returncode:
        if label == "Compile per-user offline setup":
            match = re.search(rb"Error on line ([0-9]{1,5}) ", child.stderr)
            if match:
                print("Setup script error near line", int(match.group(1)), flush=True)
        # Keep paths and third-party logs out of public checks.
        raise RuntimeError(f"{label}: exit {child.returncode}")
    return child.stdout


def verify_engine(banner):
    prefix = b"Compiler engine version: "
    engines = [line for line in banner.splitlines() if line.startswith(prefix)]
    require(engines == [prefix + b"Inno Setup 6.7.1"], "Unexpected Inno Setup engine")
    print("Verified Inno Setup 6.7.1", flush=True)


def verify_helper(path, stage):
    """Check the GUI host before Inno compresses its resources."""
    binary = path.read_bytes()
    pe = int.from_bytes(binary[60:64], "little")
    require(
        binary.startswith(b"MZ") and binary[pe : pe + 6] == b"PE\0\0\x64\x86",
        "Unexpected helper architecture",
    )
    encodings = ("utf-8", "utf-16-le")
    for attr in ('level="asInvoker"', 'uiAccess="false"'):
        require(
            any(attr.encode(enc) in binary for enc in encodings),
            "Missing standard-user manifest",
        )
    markers = (
        ".pdb",
        str(ROOT),
        str(stage),
        str(Path.home()),
        "/Users/",
        "/workspace/",
        "\\Users\\",
    )
    lower = binary.lower()
    require(
        b"RSDS" not in binary
        and not any(
            marker.encode(enc).lower() in lower
            for marker in markers
            for enc in encodings
        ),
        "Unexpected debug data or build path in helper",
    )


def compile_setup(stage):
    system = Path(os.environ["SystemRoot"])
    shell = system / "System32/WindowsPowerShell/v1.0/powershell.exe"
    inno = Path(os.environ["ProgramFiles(x86)"]) / "Inno Setup 6"
    run(
        "Check Microsoft and Inno Setup publishers",
        [
            shell,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            r"""
            $ErrorActionPreference = 'Stop'
            $folder = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6'
            foreach ($binary in 'ISCC.exe','ISCmplr.dll','ISPP.dll') {
                $path = Join-Path $folder $binary
                $sig = Get-AuthenticodeSignature -LiteralPath $path
                if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.GetNameInfo('SimpleName',$false) -ne 'Pyrsys B.V.') { exit 2 }
            }
            """,
        ],
        stage,
    )
    (stage / "app.manifest").write_text(
        '<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">'
        '<trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>'
        '<requestedExecutionLevel level="asInvoker" uiAccess="false"/>'
        "</requestedPrivileges></security></trustInfo></assembly>",
        encoding="ascii",
    )
    run(
        "Build desktop host",
        [sys.executable, "-I", "-B", HERE / "host.py", stage],
        stage,
    )
    verify_helper(stage / "ProjectAuditor.exe", stage)
    # /Qp suppresses the engine banner. Keep raw compiler output private.
    banner = run(
        "Compile per-user offline setup",
        [inno / "ISCC.exe", "desktop.iss"],
        stage,
    )
    verify_engine(banner)


def build(wheel, cache, output):
    require(
        sys.platform == "win32" and struct.calcsize("P") == 8,
        "Use a Windows x64 builder",
    )
    output.mkdir(parents=True, exist_ok=True)
    require(
        not output.is_symlink() and not any(output.iterdir()),
        "Use a new output directory",
    )
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        name = prepare(wheel, cache, stage)
        compile_setup(stage)
        result = stage / "result" / name
        require(
            50 * 1024**2 < result.stat().st_size < 450 * 1024**2,
            "Unexpected setup size",
        )
        with result.open("rb") as src, (output / name).open("xb") as dest:
            shutil.copyfileobj(src, dest)
    print(digest(output / name), name)


if __name__ == "__main__":
    if len(sys.argv) != 5 or sys.argv[1] != "--offline":
        raise SystemExit("Usage: setup.py --offline WHEEL CACHE EMPTY-OUTPUT-DIRECTORY")
    try:
        build(
            Path(sys.argv[2]).absolute(),
            Path(sys.argv[3]).absolute(),
            Path(sys.argv[4]).absolute(),
        )
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit(
            str(exc)
            if isinstance(exc, (ValueError, RuntimeError))
            else type(exc).__name__
        ) from None

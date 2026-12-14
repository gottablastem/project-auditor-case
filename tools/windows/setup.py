"""Build the consented Windows online Setup from the exact application wheel.

Run on Windows x64: python -I tools/windows/setup.py --online WHEEL EMPTY-DIR
Building Setup does not contact the network, install packages or bundle a runtime.
"""

import ast
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib
import zipfile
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


def inputs(stage):
    # Read the same pins as the unpacker without executing it on the build host.
    pins = {}
    tree = ast.parse((stage / "bundle.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            var = node.targets[0]
            if isinstance(var, ast.Name) and var.id in {
                "APP_VERSION",
                "APP_SHA",
                "APP_SIZE",
                "LOCK_SHA",
            }:
                pins[var.id] = ast.literal_eval(node.value)
    lock = stage / "windows-inputs.json"
    require(digest(lock) == pins["LOCK_SHA"], "Changed runtime lock")
    items = json.loads(lock.read_bytes())
    require(
        len(items) == 21 and len({i["file"] for i in items}) == 21,
        "Incomplete runtime lock",
    )
    require(sum(i["size"] for i in items) == 283_561_979, "Update the download notice")
    downloads = []
    python = None
    for item in items:
        url, file, sha = item["url"], item["file"], item["sha256"]
        require(
            re.fullmatch(r"[a-zA-Z0-9._+-]+", file)
            and re.fullmatch(r"[a-f0-9]{64}", sha),
            "Invalid package name or digest",
        )
        if item["name"] == "cpython":
            require(
                python is None
                and file == "python-3.14.11-embed-amd64.zip"
                and url == "https://www.python.org/ftp/python/3.14.11/" + file,
                "Unexpected Python source",
            )
            python = item
        else:
            require(
                file.endswith(".whl")
                and re.fullmatch(
                    r"https://files\.pythonhosted\.org/packages/[a-f0-9/]+/"
                    + re.escape(file),
                    url,
                ),
                "Unexpected dependency source",
            )
        downloads.append(f"    Downloads.Add('{url}', '{file}', '{sha}');")
    require(python is not None, "Missing interpreter")
    (stage / "downloads.iss").write_text("\n".join(downloads) + "\n", encoding="ascii")
    return pins, python


def prepare(wheel, stage):
    for name in ("bundle.py", "windows-inputs.json"):
        original = HERE / name
        require(original.is_file() and not original.is_symlink(), "Missing input")
        (stage / name).write_bytes(original.read_bytes().replace(b"\r\n", b"\n"))
    pins, python = inputs(stage)
    version = pins["APP_VERSION"]
    source = ROOT / "source"
    project = tomllib.loads((source / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    require(
        re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
        and version == project["version"],
        "Wrong source version",
    )
    require(
        wheel.name == f"project_auditor-{version}-py3-none-any.whl"
        and wheel.is_file()
        and not wheel.is_symlink()
        and wheel.stat().st_size == pins["APP_SIZE"],
        "Unexpected app wheel",
    )
    shutil.copyfile(wheel, stage / wheel.name)
    require(digest(stage / wheel.name) == pins["APP_SHA"], "Changed app wheel")
    with zipfile.ZipFile(stage / wheel.name) as archive:
        require(
            archive.read("project_auditor/desktop.py")
            == (source / "app.py").read_bytes().replace(b"\r\n", b"\n"),
            "Wheel and checkout differ",
        )
    for original, name, sha in (
        (ROOT / "LICENSE", "LICENSE", LICENSE_SHA),
        (source / "frontend/project-auditor.ico", "app.ico", ICO_SHA),
    ):
        data = original.read_bytes()
        if name == "LICENSE":
            data = data.replace(b"\r\n", b"\n")
        (stage / name).write_bytes(data)
        require(digest(stage / name) == sha, "Unexpected license or icon")
    info = {
        "@VERSION@": version,
        "@CPYTHON@": python["file"],
        "@CPYTHON_HASH@": python["sha256"],
        "@BUNDLE_HASH@": digest(stage / "bundle.py"),
        "@LOCK_HASH@": pins["LOCK_SHA"],
        "@WHEEL@": wheel.name,
        "@WHEEL_HASH@": pins["APP_SHA"],
    }
    for name in ("host.cs", "bootstrap.cs"):
        code = (HERE / name).read_text(encoding="utf-8")
        for token, value in info.items():
            code = code.replace(token, value)
        require(not re.search(r"@[A-Z_]+@", code), "Unknown launcher template field")
        (stage / name).write_text(code, encoding="utf-8")
    output = f"Project-Auditor-{version}-Windows-x64-Online-Setup"
    header = f'#define BuildVersion "{version}"\n#define OutputName "{output}"\n#define WheelName "{wheel.name}"\n'
    # PREPROCVER comes from the signed engine, not ISCC's zero PE file version.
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
        timeout=180,
        env=env,
        check=False,
    )
    if child.returncode:
        if label in {"Build host.cs", "Build bootstrap.cs"}:
            errors = re.findall(rb"\bCS[0-9]{4}:", child.stdout + b"\n" + child.stderr)
            for error in sorted(set(errors))[:8]:
                print(error[:-1].decode("ascii"), flush=True)
        if label == "Compile per-user online setup":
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
    """Check both managed binaries before Inno compresses their resources."""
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
    compiler = system / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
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
            $csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
            $sig = Get-AuthenticodeSignature -LiteralPath $csc
            if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') { exit 1 }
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
    for source, output, reference in (
        ("host.cs", "ProjectAuditor.exe", "System.Core.dll"),
        ("bootstrap.cs", "bootstrap.exe", "System.IO.Compression.dll"),
    ):
        run(
            "Build " + source,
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
                "/out:" + output,
                "/reference:System.dll",
                "/reference:" + reference,
                source,
            ],
            stage,
        )
        verify_helper(stage / output, stage)
    # /Qp suppresses the engine banner. Keep raw compiler output private.
    banner = run(
        "Compile per-user online setup",
        [inno / "ISCC.exe", "desktop.iss"],
        stage,
    )
    verify_engine(banner)


def build(wheel, output):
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
        name = prepare(wheel, stage)
        compile_setup(stage)
        result = stage / "result" / name
        require(0 < result.stat().st_size < 8 * 1024**2, "Unexpected setup size")
        with result.open("rb") as src, (output / name).open("xb") as dest:
            shutil.copyfileobj(src, dest)
    print(digest(output / name), name)


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "--online":
        raise SystemExit("Usage: setup.py --online WHEEL EMPTY-OUTPUT-DIRECTORY")
    try:
        build(Path(sys.argv[2]).absolute(), Path(sys.argv[3]).absolute())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit(
            str(exc)
            if isinstance(exc, (ValueError, RuntimeError))
            else type(exc).__name__
        ) from None

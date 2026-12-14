"""Build the in-process Windows x64 desktop entry point in a verified stage."""

import os
import re
import shutil
import struct
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent


def require(ok):
    if not ok:
        raise ValueError("Invalid host input or toolchain")


def link_errors(output):
    """Return only MSVC error numbers and known symbols, never compiler prose."""
    symbols = (
        "__security_cookie",
        "__security_check_cookie",
        "__GSHandlerCheck",
        "__chkstk",
        "memcpy",
        "memmove",
        "memset",
        "memcmp",
        "wcslen",
        "__guard_dispatch_icall_fptr",
        "__guard_check_icall_fptr",
        "StartAuditor",
    )
    seen = set()
    for line in output.splitlines():
        match = re.search(rb"\bLNK[0-9]{4}:", line)
        if not match:
            continue
        code = match.group()[:-1].decode("ascii")
        # A 2019 may also name the calling function. Inspect the first
        # symbol only, so the caller cannot be mistaken for the missing one.
        words = line[match.end() :].split()
        item = code
        if code in {"LNK2001", "LNK2019"} and len(words) >= 4:
            first = words[3].decode("ascii", errors="replace")
            if first in symbols:
                item += " " + first
        if item not in seen:
            yield item
            seen.add(item)
            if len(seen) == 10:
                return


def run(stage, args, status, env):
    result = subprocess.run(
        args,
        cwd=stage,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=100,
        check=False,
    )
    if result.returncode:
        # Never publish diagnostics containing build paths or environment values.
        if status == 36:
            for diagnostic in link_errors(result.stdout + b"\n" + result.stderr):
                print(diagnostic, flush=True)
        print("Desktop host build step", status, "exit", result.returncode)
        raise SystemExit(status)
    return result.stdout


def verify(stage, paths, env, status):
    shell = Path(env["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    require(all(p.is_file() for p in paths))
    run(
        stage,
        [
            shell,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            r"""
            $ErrorActionPreference = 'Stop'
            foreach ($tool in $env:PA_BUILD_TOOLS.Split('|')) {
                $sig = Get-AuthenticodeSignature -LiteralPath $tool
                if ($sig.Status -ne 'Valid' -or
                    $sig.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation(,|$)') { exit 1 }
            }
            """,
        ],
        status,
        dict(env, PA_BUILD_TOOLS="|".join(map(str, paths))),
    )


def toolchain(stage, env):
    # Read the selected MSVC and SDK directories directly. No batch scripts,
    # registry overrides, downloaded tools or compiler discovery through PATH.
    pf = Path(env["PROGRAMFILES"])
    x86 = Path(env["PROGRAMFILES(X86)"])
    where = x86 / "Microsoft Visual Studio/Installer/vswhere.exe"
    verify(stage, [where], env, 31)
    location = (
        run(
            stage,
            [
                where,
                "-latest",
                "-products",
                "*",
                "-utf8",
                "-requires",
                "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                "-property",
                "installationPath",
            ],
            32,
            env,
        )
        .decode("utf-8-sig")
        .strip()
    )
    require(location and "\n" not in location)
    vs = Path(location).resolve(strict=True)
    require(any(vs.is_relative_to(base.resolve()) for base in (pf, x86)))
    version = (
        (vs / "VC/Auxiliary/Build/Microsoft.VCToolsVersion.default.txt")
        .read_text(encoding="utf-8-sig")
        .strip()
    )
    require(re.fullmatch(r"\d+\.\d+\.\d+", version))
    vc = vs / "VC/Tools/MSVC" / version
    binary = vc / "bin/Hostx64/x64"
    compiler, linker = binary / "cl.exe", binary / "link.exe"
    kits = x86 / "Windows Kits/10"
    versions = sorted(
        (
            p.name
            for p in (kits / "Include").iterdir()
            if re.fullmatch(r"10\.0\.\d+\.\d+", p.name)
        ),
        key=lambda name: tuple(map(int, name.split("."))),
        reverse=True,
    )
    for sdk in versions:
        headers, libs = kits / "Include" / sdk, kits / "Lib" / sdk
        rc = kits / "bin" / sdk / "x64/rc.exe"
        if all(
            p.is_file()
            for p in (
                rc,
                headers / "um/windows.h",
                headers / "ucrt/stdio.h",
                libs / "um/x64/kernel32.lib",
                libs / "um/x64/user32.lib",
                libs / "um/x64/shell32.lib",
            )
        ):
            break
    else:
        raise ValueError("Windows SDK unavailable")
    verify(stage, [compiler, linker, rc], env, 33)
    env["INCLUDE"] = os.pathsep.join(
        map(
            str,
            (
                vc / "include",
                headers / "ucrt",
                headers / "shared",
                headers / "um",
                headers / "winrt",
            ),
        )
    )
    env["LIB"] = str(libs / "um/x64")
    return compiler, linker, rc


def verify_imports(exe):
    """Check our own x64 host's PE import table without executing it."""
    require(1024 < exe.stat().st_size < 256 * 1024)
    data = exe.read_bytes()
    require(data[:2] == b"MZ")
    pe = struct.unpack_from("<I", data, 60)[0]
    require(data[pe : pe + 4] == b"PE\0\0")
    machine, count = struct.unpack_from("<HH", data, pe + 4)
    optional = pe + 24
    require(machine == 0x8664 and 1 <= count <= 32)
    require(struct.unpack_from("<H", data, optional)[0] == 0x20B)
    require(struct.unpack_from("<H", data, optional + 68)[0] == 2)
    require(struct.unpack_from("<I", data, optional + 108)[0] == 16)
    directories = optional + 112
    # No delay-loaded imports or managed entry point.
    require(data[directories + 13 * 8 : directories + 15 * 8] == bytes(16))
    size = struct.unpack_from("<H", data, pe + 20)[0]
    require(size >= 112 + 16 * 8)
    sections = [
        struct.unpack_from("<III", data, optional + size + 40 * i + 12)
        for i in range(count)
    ]

    def offset(rva, length):
        for va, raw_size, raw in sections:
            if va <= rva and rva + length <= va + raw_size:
                start = raw + rva - va
                require(start + length <= len(data))
                return start
        raise ValueError("Host import outside section")

    table, length = struct.unpack_from("<II", data, directories + 8)
    require(length >= 80)
    start = offset(table, 80)
    allowed = {b"kernel32.dll", b"user32.dll", b"shell32.dll"}
    for index in range(3):
        row = start + index * 20
        name = struct.unpack_from("<I", data, row + 12)[0]
        pos = offset(name, 1)
        end = data.find(b"\0", pos, pos + 32)
        require(end > pos and offset(name, end + 1 - pos) == pos)
        dll = data[pos:end].lower()
        require(dll in allowed)
        allowed.remove(dll)
    require(data[start + 60 : start + 80] == bytes(20))


def main():
    require(sys.platform == "win32" and len(sys.argv) == 2)
    stage = Path(sys.argv[1])
    require(stage.is_absolute() and stage.is_dir())
    require(all((stage / name).is_file() for name in ("app.ico", "app.manifest")))
    require(not (stage / "ProjectAuditor.exe").exists())
    project = HERE.parents[1] / "source/pyproject.toml"
    version = tomllib.loads(project.read_text(encoding="utf-8"))["project"]["version"]
    require(re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", version))
    prefix = f"#define APP_VERSION {version.replace('.', ',')},0\n"
    prefix += f'#define APP_VERSION_TEXT "{version}.0\\0"\n'
    (stage / "host.rc").write_text(
        prefix + (HERE / "host.rc").read_text(encoding="ascii"), encoding="ascii"
    )
    shutil.copyfile(HERE / "host.c", stage / "host.c")
    keep = {
        "SYSTEMROOT",
        "WINDIR",
        "SYSTEMDRIVE",
        "COMSPEC",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMW6432",
        "PROGRAMDATA",
        "LOCALAPPDATA",
        "APPDATA",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
    }
    env = {k.upper(): v for k, v in os.environ.items() if k.upper() in keep}
    env["PATH"] = str(Path(env["SYSTEMROOT"]) / "System32")
    compiler, linker, rc = toolchain(stage, env)
    run(stage, [rc, "/nologo", "/fohost.res", "host.rc"], 34, env)
    run(
        stage,
        [
            compiler,
            "/nologo",
            "/TC",
            "/std:c17",
            "/utf-8",
            "/O1",
            "/Zl",
            "/GS",
            "/W4",
            "/WX",
            "/DNDEBUG",
            "/DUNICODE",
            "/D_UNICODE",
            "/c",
            "host.c",
        ],
        35,
        env,
    )
    run(
        stage,
        [
            linker,
            "/NOLOGO",
            "/MACHINE:X64",
            "/SUBSYSTEM:WINDOWS",
            "/INCREMENTAL:NO",
            "/DEBUG:NONE",
            "/DYNAMICBASE",
            "/HIGHENTROPYVA",
            "/NXCOMPAT",
            "/NODEFAULTLIB",
            "/ENTRY:StartAuditor",
            "/CETCOMPAT",
            "/MANIFEST:NO",
            "/OPT:REF",
            "/OPT:ICF",
            "/OUT:ProjectAuditor.exe",
            "host.obj",
            "host.res",
            "kernel32.lib",
            "user32.lib",
            "shell32.lib",
        ],
        36,
        env,
    )
    verify_imports(stage / "ProjectAuditor.exe")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, struct.error, subprocess.SubprocessError):
        raise SystemExit(30) from None

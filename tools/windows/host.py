"""Build the in-process Windows x64 desktop entry point in a verified stage."""

import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent


def require(ok):
    if not ok:
        raise ValueError("Invalid host input or toolchain")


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
                libs / "ucrt/x64/libucrt.lib",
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
    env["LIB"] = os.pathsep.join(
        map(str, (vc / "lib/x64", libs / "um/x64", libs / "ucrt/x64"))
    )
    return compiler, linker, rc


def main():
    require(sys.platform == "win32" and len(sys.argv) == 2)
    stage = Path(sys.argv[1])
    require(stage.is_absolute() and stage.is_dir())
    require(
        all(
            (stage / f).is_file()
            for f in (
                "app.ico",
                "app.manifest",
                "payload/runtime/python314.dll",
                "payload/runtime/pythonw.exe",
                "payload/runtime/python314._pth",
            )
        )
    )
    require(not (stage / "ProjectAuditor.exe").exists())
    project = HERE.parents[1] / "source/pyproject.toml"
    version = tomllib.loads(project.read_text(encoding="utf-8"))["project"]["version"]
    require(re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", version))
    prefix = f"#define APP_VERSION {version.replace('.', ',')},0\n"
    prefix += f'#define APP_VERSION_TEXT "{version}.0\\0"\n'
    (stage / "host.rc").write_text(
        prefix + (HERE / "host.rc").read_text(encoding="ascii"), encoding="ascii"
    )
    shutil.copyfile(HERE / "host.cpp", stage / "host.cpp")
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
            "/std:c++17",
            "/utf-8",
            "/EHsc",
            "/O2",
            "/MT",
            "/GS",
            "/guard:cf",
            "/W4",
            "/WX",
            "/DNDEBUG",
            "/DUNICODE",
            "/D_UNICODE",
            "/c",
            "host.cpp",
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
            "/GUARD:CF",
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


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, subprocess.SubprocessError):
        raise SystemExit(30) from None

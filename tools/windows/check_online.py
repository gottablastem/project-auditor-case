"""Build and test the online wizard on a disposable windows-2025 runner.

No release, browser automation, credentials or other accounts. Only the tested
online installer and its checksum can be retained, after the last check.
The hosted runner normally has admin rights. Use Windows Basic User for all
installer/UI interactions and refuse to continue if it is still an administrator.
"""

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSION = "3.0.4"
INPUTS = {
    "exercise_project.py": "e5532c27d371837046a8ee1510111fa2c442ac0ed3d7e9b756afd33d5d895df8",
    "../check_installer.py": "b4121bab8a695937ba4c3faff8ebadaf428f20a65226b0db4247bc53ab3fd56d",
    "setup.py": "07b8742082c997343697fe9b243815db66dd474ce2666b6148bc98747486b877",
    "desktop.iss": "26830b65c21101ccd6f593a9bcd66396c915f21a92f1d20cda1781158b52ea68",
    "launcher.cs": "0fe989b774483650746138a3637836d484f0390699f8a62d8944d5da73b314d9",
    "bootstrap.cs": "08484b215eb557544406639288a9afbc65118e96e45eec8282487638741f438d",
    "bundle.py": "14da5c0bc80a214a17ea59576ba8b3dd31c0333091043f2e647a9dbd67e9e804",
    "windows-inputs.json": "a061b0907b262bc01f5f7aeea5ac9b1cd1a51d4c820aef569d1da01dadf7db72",
    "verify_runtime.py": "baf2c829f16a9a82cb01f8b2a51e5eea8954c7feeb216f660283a2fc836c8bf6",
    "exercise.py": "40e9e81e0317390ee84609c42bad661111b489828cc98de43f12d9b035e39434",
}
EVENTS = {
    "basic-user": "No admin rights or Python commands on PATH",
    "station-interactive": "Interactive station; native controls, no screenshots",
    "station-noninteractive": "Non-interactive station; controls only, no visible desktop evidence",
    "ready": "Setup ready",
    "declined": "No is default; declining returned to Ready with no package files or installation",
    "consented": "Confirmed download notice in the real English wizard",
    "installed": "Finish instructions, launch option, Start shortcut and user uninstall entry verified",
    "22-archives": "Checked installed runtime against all 21 source archives and app wheel",
    "start-link": "Start link target, arguments and AppUserModelID verified",
    "maximized-icons": "Start opened private pythonw; IsZoomed and both window icons verified",
    "sample": "Installed launcher rendered the offline sample",
    "parser-and-vault": "AppID, icon resolutions, pythonw DOCX worker and encrypted sample verified",
    "project-window": "Measured project form geometry in the installed desktop",
    "no-overwrite": "Existing application rejected before a second download; both projects intact",
    "uninstalled": "Uninstalled; app and shortcut removed, both encrypted sample files preserved",
}


def check(condition, reason):
    if not condition:
        raise SystemExit(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verified_recipe():
    for name, sha in INPUTS.items():
        path = HERE / name
        check(
            path.is_file() and not path.is_symlink() and digest(path) == sha,
            f"Unexpected input: {name}",
        )
    spec = importlib.util.spec_from_file_location(
        "recipe", HERE.parent / "check_installer.py"
    )
    recipe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(recipe)
    return recipe


def clean_env():
    keep = {
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "WINDIR",
        "COMSPEC",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMW6432",
        "HOMEDRIVE",
        "HOMEPATH",
        "USERNAME",
        "USERDOMAIN",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "PATHEXT",
        "PSMODULEPATH",
        "PUBLIC",
        "ALLUSERSPROFILE",
        "OS",
        "COMPUTERNAME",
    }
    env = {key.upper(): val for key, val in os.environ.items() if key.upper() in keep}
    env["PATH"] = str(Path(env["SYSTEMROOT"]) / "System32")

    return env


def firewall(script, name):
    powershell = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    return subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$ErrorActionPreference='Stop';" + script,
        ],
        check=False,
        env={**clean_env(), "PA_FIREWALL_GROUP": name, "PA_TEST_VERSION": VERSION},
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=60,
    ).returncode


@contextmanager
def offline_desktop():
    # Setup downloads are allowed; the installed launcher and desktop do not need them.
    # Never enable/disable profiles or change system defaults. Remove only our own rules.
    name = "PA-Proof-" + uuid.uuid4().hex
    try:
        result = firewall(
            r"""
          if ((Get-NetFirewallProfile -PolicyStore ActiveStore | Where-Object Enabled -eq True).Count -ne 3) { exit 3 }
          $dir = Join-Path $env:LOCALAPPDATA ('Programs\Project Auditor Desktop\' + $env:PA_TEST_VERSION)
          $paths = @('Project Auditor.exe', 'runtime\python.exe', 'runtime\pythonw.exe',
                     'runtime\site-packages\PySide6\QtWebEngineProcess.exe')
          foreach ($item in $paths) {
              $path = Join-Path $dir $item
              $rule = New-NetFirewallRule -DisplayName $env:PA_FIREWALL_GROUP -Group $env:PA_FIREWALL_GROUP -Direction Outbound -Profile Any -Program $path -Action Block
              $live = Get-NetFirewallRule -PolicyStore ActiveStore -Name $rule.Name
              if ($live.Enabled -ne 'True' -or $live.Action -ne 'Block' -or
                  ($live | Get-NetFirewallApplicationFilter).Program -ne $path) { exit 4 }
          }
        """,
            name,
        )
        if result == 0:
            print(
                "Outbound rules active for the app, private Python and Qt renderer",
                flush=True,
            )
        else:
            print(
                "::warning::App-only network isolation unavailable. Do not treat this as proof of offline launch.",
                flush=True,
            )
        yield
    finally:
        result = firewall(
            r"""
          Get-NetFirewallRule -Group $env:PA_FIREWALL_GROUP -ErrorAction SilentlyContinue | Remove-NetFirewallRule
          exit 0
        """,
            name,
        )
        check(result == 0, "Could not verify temporary test rule cleanup")


def project_results(test):
    path = test / "project.json"
    check(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= 1024,
        "Missing desktop measurements",
    )
    stats = json.loads(path.read_bytes())
    columns = (
        "lean",
        "reduced",
        "frames",
        "samples",
        "peak_outliers",
        "first",
        "settled",
        "model",
    )
    check(
        isinstance(stats, dict) and set(stats) == set(columns),
        "Unexpected measurement fields",
    )
    check(
        all(type(n) is int and 0 <= n <= 1_000_000 for n in stats.values()),
        "Invalid measurement",
    )
    print(
        "Project window:",
        " ".join(f"{key}={stats[key]}" for key in columns),
        flush=True,
    )


def test_as_user(test):
    shell = Path(os.environ["SystemRoot"]) / "System32/runas.exe"
    command = subprocess.list2cmdline(
        [sys.executable, "-I", "-B", str(HERE / "exercise.py")]
    )
    result = subprocess.run(
        [shell, "/trustlevel:0x20000", command],
        check=False,
        env=clean_env(),
        cwd=test,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
    )
    check(result.returncode == 0, "Windows Basic User is not available on this runner")
    status = test / "steps.txt"
    expected = [{"station-interactive", "station-noninteractive"}]
    expected = [{"basic-user"}, *expected, *[{name} for name in list(EVENTS)[3:]]]
    cursor = 0
    end = time.monotonic() + 1000
    start_timeout = time.monotonic() + 35
    while time.monotonic() < end:
        if status.is_file():
            lines = status.read_bytes().split(b"\n")[:-1]
            for raw in lines[cursor:]:
                label = raw.strip().decode("ascii")
                if re.fullmatch("failed-[a-zA-Z]+-[0-9]+", label):
                    raise SystemExit(label)
                check(
                    cursor < len(expected) and label in expected[cursor],
                    "Unexpected test result",
                )
                print(EVENTS[label], flush=True)
                cursor += 1
                if label == "project-window":
                    project_results(test)
                if label == "uninstalled":
                    return
        check(
            cursor or time.monotonic() < start_timeout,
            "Restricted desktop did not start",
        )
        time.sleep(0.5)
    raise SystemExit("Windows setup test timed out")


def stage_checked(setup, sha, dest):
    name = f"Project-Auditor-{VERSION}-Windows-x64-Setup.exe"
    check(setup.is_file() and not setup.is_symlink(), "Invalid Setup file")
    data = setup.read_bytes()
    check(
        0 < len(data) < 8 * 1024**2
        and data.startswith(b"MZ")
        and hashlib.sha256(data).hexdigest() == sha,
        "Setup changed after the test",
    )
    dest.mkdir()
    with (dest / name).open("xb") as stream:
        stream.write(data)
    check(digest(dest / name) == sha, "Setup copy changed")
    with (dest / "SHA256SUMS").open("x", encoding="ascii", newline="\n") as stream:
        stream.write(f"{sha}  {name}\n")
    check(
        {p.name for p in dest.iterdir()} == {name, "SHA256SUMS"}
        and all(p.is_file() and not p.is_symlink() for p in dest.iterdir()),
        "Unexpected output",
    )
    print(f"Checked online installer: {name} ({len(data)} bytes), SHA-256 {sha}")


def main():
    check(
        sys.platform == "win32"
        and sys.flags.isolated
        and len(sys.argv) == 1
        and os.environ.get("GITHUB_REPOSITORY") == "gottablastem/project-auditor-case"
        and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        and os.environ.get("GITHUB_REF") == "refs/heads/main"
        and os.environ.get("RUNNER_OS") == "Windows"
        and os.environ.get("RUNNER_ARCH") == "X64"
        and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted",
        "Use only the manual workflow on a fresh public Windows runner",
    )
    recipe = verified_recipe()
    test = Path(os.environ["LOCALAPPDATA"]) / "AuditorSetupProof304"
    test.mkdir()
    (test / "disposable").write_text("windows-2025", encoding="ascii")
    wheel = recipe.wheel_for_setup(test)
    out = test / "out"
    result = subprocess.run(
        [sys.executable, "-I", "-B", HERE / "setup.py", "--online", wheel, out],
        check=False,
        cwd=test,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env=clean_env(),
        timeout=300,
    )
    stages = {
        "Check Microsoft and Inno Setup publishers",
        "Build launcher.cs",
        "Build bootstrap.cs",
        "Compile per-user online setup",
        "Verified Inno Setup 6.7.1",
    }
    for line in result.stdout.decode("ascii", "ignore").splitlines():
        if line in stages or re.fullmatch(
            r"Setup script error near line [0-9]{1,5}", line
        ):
            print(line, flush=True)
    if result.returncode:
        # Never pass through compiler diagnostics or third-party logs.
        for stage in stages:
            if match := re.search(
                re.escape(stage) + r": exit (-?[0-9]+)",
                result.stderr.decode("ascii", "ignore"),
            ):
                raise SystemExit(f"{stage} failed: {match.group(1)}")
        raise SystemExit("Windows setup builder rejected the candidate")
    setup = out / f"Project-Auditor-{VERSION}-Windows-x64-Online-Setup.exe"
    check(
        list(out.iterdir()) == [setup] and not setup.is_symlink(),
        "Unexpected build output",
    )
    recipe.no_build_paths(setup, test)
    sha = digest(setup)
    print(
        f"Testing {setup.name} ({setup.stat().st_size} bytes), SHA-256 {sha}",
        flush=True,
    )
    with offline_desktop():
        test_as_user(test)
    check(digest(setup) == sha, "Setup changed during testing")
    if os.environ.get("PA_KEEP") == "retain":
        stage_checked(setup, sha, HERE.parents[1] / "checked")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - the public log must not include system paths
        # Only the category, never third-party logs, local paths or credential data.
        raise SystemExit(type(exc).__name__) from None

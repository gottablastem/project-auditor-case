"""Exercise the actual offline installer only on a disposable hosted Windows VM.

The builder fetches locked inputs up front. The installer does not: it runs
as a Basic User under verified, temporary, per-executable outbound blocks.
The controller does not change global defaults, disable the NIC or publish files.
"""

import hashlib
import importlib.util
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSION = "3.0.5"
INPUTS = {
    "exercise_project.py": "e1f0c6fbe23f6eb730792ec1c47bd60f52e50342243996e4c57d28c3d5b9b135",
    "../check_installer.py": "130fcfe10c69f7ac84e1ea1c13055b3ad287de5ba3fca5f2bf70c36abc8ec8ec",
    "setup.py": "56e2150ac2d8214f988ccd56273fbed1626ad6f1e8b59bae5de5a9dfbc3a0f1f",
    "desktop.iss": "6895ec2a3a6624ac245e3dcb45671d13b9efd0f809885f55291f11e95e4f4dc2",
    "legal/CPYTHON-NOTICE.txt": "cbefef343cd30a46470b4b1491dcf220037e0e21e81be076c2bf16ea2d7627f9",
    "legal/TERMS.txt": "4bf2bbd30ced275727ef3b3d14eb733232ee4330619be515c0efd589f943b39d",
    "exercise_performance.py": "a841d0706bfbab333e9a82acec0018378c8a6e9d5429291a50aacbbce66752e0",
    "host.cpp": "4e1e910df11c0bff73384c6b59f84c07bd1c93bb28b64f8b494e6168cb38568b",
    "host.rc": "64fb2ead6d5df3a564b6a07049f835d302efc2923f69a1549ae9956aab1fff6c",
    "host.py": "29048466c9affb463614dfa952d31f3a15f4b55b7476747a93205a8257fe9cad",
    "bundle.py": "a55ba57f3993ff5c8cc331629e2b11d4594395b0dff4dc9594afef81ab1521ad",
    "windows-inputs.json": "a061b0907b262bc01f5f7aeea5ac9b1cd1a51d4c820aef569d1da01dadf7db72",
    "verify_runtime.py": "baf2c829f16a9a82cb01f8b2a51e5eea8954c7feeb216f660283a2fc836c8bf6",
    "exercise.py": "8e3341c7e6f02721c0c0e3864e0087cd9d73fc1f2dd834a786ed4cdbab670237",
}
EVENTS = {
    "basic-user": "No admin rights or Python commands on PATH",
    "station-interactive": "Interactive station; native controls, no screenshots",
    "station-noninteractive": "Non-interactive station; controls only, no visible desktop evidence",
    "protect-setup": "Blocked the temporary wizard before installation",
    "ready": "Offline wizard ready; no download step",
    "installed": "Finish instructions, launch option, Start shortcut and user uninstall entry verified",
    "22-archives": "Checked installed runtime against all 21 source archives and app wheel",
    "start-link": "Shortcut, AppUserModelID, Project Auditor name and file description verified",
    "maximized-icons": "Maximized window belongs to ProjectAuditor.exe with local Qt and Python; both icon handles present",
    "sample": "Installed launcher rendered the offline sample",
    "network-denied": "Installed interpreter denied outbound TCP by Windows (WSAEACCES)",
    "parser-and-vault": "AppID, icon resolutions, pythonw DOCX worker and encrypted sample verified",
    "project-window": "Measured the editor and saved and reopened a synthetic CAPEX change",
    "single-toggle": "Single compact button persisted across two processes",
    "performance": "Measured 18 scenario interactions in the installed application",
    "protect-repeat": "Blocked the second temporary wizard",
    "no-overwrite": "Existing application rejected before overwriting; both projects intact",
    "protect-uninstall": "Blocked the temporary uninstaller before removal",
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


def firewall(script, name, targets=()):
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
        env={
            **clean_env(),
            "PA_FIREWALL_GROUP": name,
            "PA_TARGETS": "|".join(map(str, targets)),
        },
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=60,
    ).returncode


def block(name, targets):
    """Fail closed if any executable cannot be isolated by the active policy."""
    result = firewall(
        r"""
          if ((Get-NetFirewallProfile -PolicyStore ActiveStore | Where-Object Enabled -eq True).Count -ne 3) { exit 3 }
          foreach ($path in $env:PA_TARGETS.Split('|')) {
              $rule = New-NetFirewallRule -DisplayName $env:PA_FIREWALL_GROUP -Group $env:PA_FIREWALL_GROUP -Direction Outbound -Profile Any -Program $path -Action Block
              $live = Get-NetFirewallRule -PolicyStore ActiveStore -Name $rule.Name
              if ($live.Enabled -ne 'True' -or $live.Action -ne 'Block' -or $live.Direction -ne 'Outbound' -or
                  ($live | Get-NetFirewallApplicationFilter).Program -ne $path) { exit 4 }
          }
        """,
        name,
        targets,
    )
    check(result == 0, "Outbound program rules unavailable on the test VM")


@contextmanager
def offline_desktop(setup):
    name = "PA-Proof-" + uuid.uuid4().hex
    folder = (
        Path(os.environ["LOCALAPPDATA"]) / "Programs/Project Auditor Desktop" / VERSION
    )
    check(not folder.exists(), "Use a clean Windows profile")
    try:
        block(
            name,
            [
                setup,
                folder / "unins000.exe",
                folder / "ProjectAuditor.exe",
                folder / "runtime/python.exe",
                folder / "runtime/pythonw.exe",
                folder / "runtime/site-packages/PySide6/QtWebEngineProcess.exe",
            ],
        )
        print(
            "Outbound blocked for Setup, removal, app, Python and Qt renderer",
            flush=True,
        )
        yield name
    finally:
        result = firewall(
            r"""
          Get-NetFirewallRule -Group $env:PA_FIREWALL_GROUP -ErrorAction SilentlyContinue | Remove-NetFirewallRule
          if (Get-NetFirewallRule -Group $env:PA_FIREWALL_GROUP -ErrorAction SilentlyContinue) { exit 5 }
          exit 0
        """,
            name,
        )
        check(result == 0, "Could not verify temporary test rule cleanup")


def gate_inner(test, label, name):
    """Restrict only an Inno executable under the disposable private temp path."""
    check(label in ("setup", "repeat", "uninstall"), "Unknown installer stage")
    request = test / (label + "-request")
    check(
        request.is_file()
        and not request.is_symlink()
        and request.stat().st_size <= 2048,
        "Unexpected wizard request",
    )
    source = Path(request.read_text(encoding="utf-8"))
    parent = (test / "downloads").resolve(strict=True)
    check(
        source.is_absolute()
        and source.resolve(strict=True) == source
        and parent == (test / "downloads")
        and not parent.is_junction()
        and source.is_relative_to(parent)
        and source.is_file()
        and source.suffix.lower() == ".tmp"
        and not source.is_symlink()
        and ":" not in str(source)[2:]
        and "|" not in str(source),
        "Unexpected Inno binary",
    )
    block(name, [source])
    with (test / (label + "-go")).open("x", encoding="ascii") as output:
        output.write("blocked")


def acquire_inputs(test):
    """Build-time only. Fetch exactly the upstream files in the audited lock."""
    cache = test / "inputs"
    cache.mkdir()
    items = json.loads((HERE / "windows-inputs.json").read_bytes())
    check(
        len(items) == 21 and sum(i["size"] for i in items) == 283561979,
        "Unexpected runtime inputs",
    )
    for item in items:
        url, basename = item["url"], item["file"]
        check(
            url.startswith(
                (
                    "https://www.python.org/ftp/python/",
                    "https://files.pythonhosted.org/packages/",
                )
            )
            and re.fullmatch(r"[a-zA-Z0-9._+-]+", basename)
            and url.endswith("/" + basename),
            "Unexpected archive URL",
        )
        path = cache / basename
        with urllib.request.urlopen(url, timeout=120) as response:
            check(response.url == url, "Input redirected")
            data = response.read(item["size"] + 1)
        check(
            len(data) == item["size"]
            and hashlib.sha256(data).hexdigest() == item["sha256"],
            "Unexpected upstream file",
        )
        with path.open("xb") as stream:
            stream.write(data)
    # A positive control on a known official build origin, no application data.
    address = socket.getaddrinfo(
        "www.python.org", 443, socket.AF_INET, socket.SOCK_STREAM
    )[0][4][0]
    check(ipaddress.ip_address(address).is_global, "Unexpected control address")
    with socket.create_connection((address, 443), timeout=10):
        (test / "origin").write_text(address, encoding="ascii")
    print("Verified 21 official archives; build host TCP control passed", flush=True)
    return cache


def project_results(test):
    return print_counts(
        test,
        "project",
        (
            "lean",
            "reduced",
            "frames",
            "samples",
            "peak_outliers",
            "first",
            "settled",
            "model",
        ),
    )


def print_counts(test, name, columns):
    path = test / (name + ".json")
    check(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= 1024,
        "Missing desktop measurements",
    )
    stats = json.loads(path.read_bytes())
    check(
        isinstance(stats, dict) and set(stats) == set(columns),
        "Unexpected measurement fields",
    )
    check(
        all(type(n) is int and 0 <= n <= 1_000_000 for n in stats.values()),
        "Invalid measurement",
    )
    print(
        name.title() + ":",
        " ".join(f"{key}={stats[key]}" for key in columns),
        flush=True,
    )


def test_as_user(test, group):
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
                if label.startswith("protect-"):
                    gate_inner(test, label.removeprefix("protect-"), group)
                print(EVENTS[label], flush=True)
                cursor += 1
                if label == "project-window":
                    project_results(test)
                if label == "performance":
                    print_counts(
                        test,
                        "performance",
                        (
                            "lean",
                            "reduced",
                            "click_p50_us",
                            "click_p95_us",
                            "idle_paints",
                            "idle_effects",
                            *(
                                f"{group}_{metric}"
                                for group in ("static", "burst")
                                for metric in (
                                    "intervals",
                                    "over25ms",
                                    "over50ms",
                                    "paints",
                                    "p50_us",
                                    "p95_us",
                                )
                            ),
                        ),
                    )
                if label == "uninstalled":
                    return
        check(
            cursor or time.monotonic() < start_timeout,
            "Restricted desktop did not start",
        )
        time.sleep(0.5)
    raise SystemExit("Windows setup test timed out")


def main():
    check(
        sys.platform == "win32"
        and sys.flags.isolated
        and len(sys.argv) == 1
        and os.environ.get("GITHUB_REPOSITORY") == "gottablastem/project-auditor-case"
        and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        and os.environ.get("GITHUB_REF") == "refs/heads/verify/windows-offline-305"
        and os.environ.get("RUNNER_OS") == "Windows"
        and os.environ.get("RUNNER_ARCH") == "X64"
        and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted",
        "Use only the manual workflow on a fresh public Windows runner",
    )
    recipe = verified_recipe()
    test = Path(os.environ["LOCALAPPDATA"]) / "AuditorSetupProof305"
    test.mkdir()
    (test / "disposable").write_text("windows-2025", encoding="ascii")
    wheel = recipe.wheel_for_setup(test)
    cache = acquire_inputs(test)
    out = test / "out"
    result = subprocess.run(
        [sys.executable, "-I", "-B", HERE / "setup.py", "--offline", wheel, cache, out],
        check=False,
        cwd=test,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env=clean_env(),
        timeout=700,
    )
    stages = {
        "Check Microsoft and Inno Setup publishers",
        "Prepare offline files",
        "Verify offline files",
        "Build desktop host",
        "Compile per-user offline setup",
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
    setup = out / f"Project-Auditor-{VERSION}-Windows-x64-Offline-Setup.exe"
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
    with offline_desktop(setup) as group:
        test_as_user(test, group)
    check(digest(setup) == sha, "Setup changed during testing")
    print("Qualification only: offline Setup unchanged. No binary upload.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - the public log must not include system paths
        # Only the category, never third-party logs, local paths or credential data.
        raise SystemExit(type(exc).__name__) from None

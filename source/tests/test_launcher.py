"""Start the real desktop from outside the checkout, without opening user files."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def launch(root, cwd):
    command = [sys.executable, str(root / "app.py"), "--smoke-test"]
    if os.name == "nt":
        command = [
            os.environ["COMSPEC"],
            "/d",
            "/c",
            "call",
            str(root / "Run.cmd"),
            "--smoke-test",
        ]
    env = os.environ.copy()
    env.setdefault("QT_QPA_PLATFORM", "windows" if os.name == "nt" else "offscreen")
    env.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
    )


def test_launch_from_another_folder(tmp_path):
    result = launch(ROOT, tmp_path)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert b"Project Auditor: sample loaded." in result.stdout


@pytest.mark.skipif(os.name != "nt", reason="Windows command launcher")
def test_missing_environment_returns_error_without_waiting(tmp_path):
    folder = tmp_path / "Project Auditor"
    folder.mkdir()
    (folder / "Run.cmd").write_bytes((ROOT / "Run.cmd").read_bytes())
    result = launch(folder, tmp_path)
    assert result.returncode == 1
    assert b"README.md" in result.stdout

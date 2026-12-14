"""The packaged document parser is a sibling executable, not another GUI."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from project_auditor import import_worker


def test_frozen_parser_uses_byte_pipes(tmp_path, monkeypatch):
    folder = tmp_path / "Project Auditor"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(folder / "Project Auditor"))
    monkeypatch.setenv("PRIVATE_TEST_TOKEN", "test context")
    name = "AuditorParser.exe" if os.name == "nt" else "AuditorParser"

    def run(command, **kwargs):
        assert len(command) == 2 and Path(command[0]) == folder / name
        assert command[1] == ".pdf"
        assert kwargs["input"] == b"synthetic pdf"
        assert kwargs["stdout"] == subprocess.PIPE
        assert kwargs["stderr"] == subprocess.DEVNULL
        assert "PRIVATE_TEST_TOKEN" not in kwargs["env"]
        assert kwargs["timeout"] == import_worker.TIMEOUT
        return subprocess.CompletedProcess(command, 0, stdout=b"synthetic text")

    monkeypatch.setattr(subprocess, "run", run)
    assert import_worker.read_complex(".pdf", b"synthetic pdf") == b"synthetic text"
    with pytest.raises(import_worker.ImportRejected):
        import_worker.read_complex(".txt", b"")

"""The packaged document parser is a sibling executable, not another GUI."""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from project_auditor import import_worker


def test_frozen_parser_uses_byte_pipes(tmp_path, monkeypatch):
    folder = tmp_path / "Project Auditor"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(folder / "Project Auditor"))
    monkeypatch.setenv("PRIVATE_TEST_TOKEN", "test context")
    name = "AuditorParser.exe" if os.name == "nt" else "AuditorParser"

    def popen(command, **kwargs):
        assert len(command) == 2 and Path(command[0]) == folder / name
        assert command[1] == ".pdf"
        assert kwargs["stdin"] == subprocess.PIPE
        assert kwargs["stdout"] == subprocess.PIPE
        assert kwargs["stderr"] == subprocess.DEVNULL
        assert "PRIVATE_TEST_TOKEN" not in kwargs["env"]
        child = MagicMock()
        child.__enter__.return_value = child
        child.returncode = 0
        child.poll.return_value = 0

        def communicate(*, input, timeout):
            assert input == b"synthetic pdf"
            assert 0 < timeout <= import_worker.TIMEOUT
            return b"synthetic text", None

        child.communicate.side_effect = communicate
        return child

    monkeypatch.setattr(subprocess, "Popen", popen)
    assert import_worker.read_complex(".pdf", b"synthetic pdf") == b"synthetic text"
    with pytest.raises(import_worker.ImportRejected):
        import_worker.read_complex(".txt", b"")

"""Synthetic checks of the local snapshot and parser boundaries."""

import subprocess
from threading import Event

import pytest

from project_auditor import files, import_worker, vault
from project_auditor.workspace import Workspace


def test_new_snapshots_require_a_nonblank_password(tmp_path):
    sample = Workspace.pilot()
    blank = " \t" * 8
    with pytest.raises(ValueError):
        vault.seal(sample, blank)
    with pytest.raises(ValueError):
        vault.backup(tmp_path / "example.audit", sample, blank)
    assert not list(tmp_path.iterdir())


def test_validation_error_does_not_expose_decrypted_fields(monkeypatch):
    password = "temporary test password"
    sample = Workspace.pilot()
    blob = vault.seal(sample, password)

    class NewWorkspace(Workspace):
        department: str

    monkeypatch.setattr(vault, "Workspace", NewWorkspace)
    with pytest.raises(ValueError, match="^Invalid snapshot$") as caught:
        vault.unseal(blob, password)
    assert caught.value.__cause__ is caught.value.__context__ is None


@pytest.mark.parametrize("with_cancel", [True, False])
@pytest.mark.parametrize("failure", ["timeout", "start"])
def test_worker_errors_do_not_carry_command_or_output(
    monkeypatch, with_cancel, failure
):
    def unavailable(*args, **kwargs):
        if failure == "timeout":
            raise subprocess.TimeoutExpired(["sample-reader"], 1, output=b"Sample")
        raise OSError("Sample path")

    target = import_worker if with_cancel else subprocess
    monkeypatch.setattr(target, "_cancellable" if with_cancel else "run", unavailable)
    with pytest.raises(import_worker.ImportRejected) as caught:
        import_worker.read_complex(
            ".docx", b"sample", stop=Event() if with_cancel else None
        )
    assert not caught.value.args
    assert caught.value.__cause__ is caught.value.__context__ is None


def test_byte_budget_precedes_worker_start(monkeypatch):
    monkeypatch.setattr(files, "MAX_FILE_BYTES", 4)
    monkeypatch.setattr(
        import_worker, "_command", lambda _: pytest.fail("Unexpected parser launch")
    )
    for sample in (b"", b"sample"):
        with pytest.raises(import_worker.ImportRejected):
            import_worker.read_complex(".docx", sample)


def test_output_budget_rejects_instead_of_truncating(monkeypatch):
    monkeypatch.setattr(import_worker, "MAX_RESULT_BYTES", 4)
    assert import_worker._checked_output(b"test") == b"test"
    for sample in (b"", b"sample"):
        with pytest.raises(import_worker.ImportRejected):
            import_worker._checked_output(sample)

"""Desktop storage contracts, using isolated paths and synthetic workspaces."""

import json
import logging
from pathlib import Path

import pytest

import app
from project_auditor import desktop_load, desktop_save, vault


@pytest.mark.parametrize(
    "kind,suffix",
    [
        ("xlsx", ".xlsx"),
        ("json", ".json"),
        ("csv", ".csv"),
        ("jira", ".csv"),
        ("html", ".html"),
        ("pdf", ".pdf"),
        ("audit", ".audit"),
    ],
)
def test_selected_format_preserves_dotted_stem_and_suffix_case(kind, suffix):
    for name in ("отчёт 14.12", "weekly.v2", "Jan.31.notes", "plain"):
        base = Path("folder.1") / name
        expected = base.with_name(name + suffix)
        assert desktop_save.output_path(base, kind) == expected
        assert desktop_save.output_path(expected, kind) == expected
        upper = base.with_name(name + suffix.upper())
        assert desktop_save.output_path(upper, kind).name == upper.name
        assert desktop_save.output_path(str(base) + ".", kind) == expected


@pytest.mark.parametrize("backup", [False, True])
def test_completed_name_cannot_bypass_overwrite_confirmation(
    backup, tmp_path, monkeypatch
):
    bridge = app.Bridge(None)
    bridge.dirty = True
    target = tmp_path / "отчёт 14.12.audit"
    target.write_bytes(b"already here")
    monkeypatch.setattr(
        app.QFileDialog,
        "getSaveFileName",
        lambda *_: (str(target.with_suffix("")), ""),
    )
    monkeypatch.setattr(bridge, "password", lambda *_: pytest.fail("No prompt"))
    op = "backup" if backup else "write"
    data = {"kind": "audit", "includeDocument": True}
    for reply in (
        bridge.request(json.dumps({"op": op, "ru": False, "data": data})),
        bridge.begin_save("audit", backup, True, False, False),
    ):
        error = json.loads(reply)["error"]
        assert ("never overwrite" if backup else "full filename") in error
        assert target.stem not in error
    assert target.read_bytes() == b"already here"
    assert list(tmp_path.iterdir()) == [target]
    assert bridge.dirty and bridge.source is None and not bridge.picking


@pytest.mark.parametrize(
    "kind,backup,entered,required",
    [("xlsx", False, ".CSV", ".xlsx"), ("audit", True, ".txt", ".audit")],
)
def test_explicit_format_conflict_is_actionable_and_private(
    kind, backup, entered, required, tmp_path, monkeypatch
):
    bridge = app.Bridge(None)
    bridge.restricted = False
    path = tmp_path / ("synthetic-name" + entered)
    monkeypatch.setattr(app.QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
    monkeypatch.setattr(bridge, "password", lambda *_: pytest.fail("No prompt"))
    op = "backup" if backup else "write"
    sync = bridge.request(json.dumps({"op": op, "ru": True, "data": {"kind": kind}}))
    worker = bridge.begin_save(kind, backup, False, False, False)
    for result in (sync, worker):
        error = json.loads(result)["error"]
        assert required in error and path.stem not in error
    assert not list(tmp_path.iterdir())
    assert not bridge.picking and bridge.saving is None


@pytest.mark.parametrize("backup", [False, True])
def test_native_save_blocks_nested_commands_and_releases_password(
    backup, tmp_path, monkeypatch
):
    bridge = app.Bridge(None)
    bridge.restricted = False
    bridge.dirty = True
    original = bridge.workspace
    base = tmp_path / "проект 14.12"
    secret = "synthetic example only"
    jobs = []
    execute = desktop_save.SaveWork.execute

    def observed(work):
        jobs.append(work)
        return execute(work)

    def password(confirm):
        assert confirm and bridge.picking
        for nested in (
            bridge.request('{"op":"demo"}'),
            bridge.begin_load("brief", False),
            bridge.begin_save("audit", True, False, False, False),
            bridge.preferences("theme", "light"),
        ):
            assert json.loads(nested)["error"]
        with pytest.raises(app.Cancelled):
            bridge.write("audit")
        assert bridge.workspace is original and bridge.dirty
        return secret

    monkeypatch.setattr(desktop_save.SaveWork, "execute", observed)
    monkeypatch.setattr(bridge, "password", password)
    monkeypatch.setattr(app.QFileDialog, "getSaveFileName", lambda *_: (str(base), ""))
    if backup:
        bridge.backup(True)
    else:
        bridge.write("audit", include_document=True)
    target = base.with_name(base.name + ".audit")
    assert vault.unseal(target.read_bytes(), secret) == original
    assert len(jobs) == 1 and jobs[0].password is None
    assert (bridge.source is None) is backup and bridge.dirty is backup
    if not backup:
        assert bridge.source.path == target
    assert not bridge.picking and bridge.saving is None


@pytest.mark.parametrize("encrypted", [False, True])
def test_load_diagnostics_exclude_input_paths_and_tracebacks(
    tmp_path, monkeypatch, caplog, capsys, encrypted
):
    filename = tmp_path / "synthetic-owner.private.pdf"
    filename.write_bytes(b"synthetic-pdf-bytes")
    secret = "never log this example"
    original = app.Workspace.pilot()
    failure = type("SensitiveThirdPartyName", (RuntimeError,), {})

    def fail(*args, **kwargs):
        try:
            raise OSError("private chained detail")
        except OSError as cause:
            raise failure(
                str(filename), secret, filename.read_bytes(), original.project.name
            ) from cause

    monkeypatch.setattr(desktop_load, "read_complex", fail)
    monkeypatch.setattr(vault, "unseal", fail)
    job = desktop_load.LoadWork(
        filename,
        "open" if encrypted else "brief",
        original,
        False,
        False,
        encrypted=b"ciphertext" if encrypted else None,
        password=secret if encrypted else None,
    )
    assert job.current is (None if encrypted else original)
    replies = []
    job.signals.done.connect(
        lambda candidate, reply: replies.append((candidate, reply))
    )
    with caplog.at_level(logging.WARNING, logger=desktop_load.__name__):
        job.run()
    assert job.current is job.password is job.encrypted is None
    assert len(replies) == 1 and replies[0][0] is None
    assert "error" in json.loads(replies[0][1])
    records = [r for r in caplog.records if r.name == desktop_load.__name__]
    assert [r.getMessage() for r in records] == ["LoadWork failed: RuntimeError"]
    assert records[0].exc_info is records[0].stack_info is None
    output = caplog.text + "".join(capsys.readouterr()) + replies[0][1]
    for private in (
        filename.name,
        str(tmp_path),
        secret,
        "synthetic-pdf-bytes",
        "SensitiveThirdPartyName",
        original.project.name,
        "private chained detail",
        "Traceback",
    ):
        assert private not in output


def test_unavailable_pool_clears_inputs_and_releases_bridge(
    tmp_path, monkeypatch, caplog
):
    bridge = app.Bridge(None)
    bridge.restricted = False
    source = tmp_path / "synthetic.audit"
    source.write_bytes(vault.MAGIC + b"0" * 100)
    output = tmp_path / "export 14.12"
    secret = "sample queue password"
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *_: (str(source), "")
    )
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *_: (str(output), "")
    )
    monkeypatch.setattr(bridge, "password", lambda *_: secret)
    monkeypatch.setattr(app, "paint_brief", lambda *_: b"test")
    started = []

    class Unavailable:
        def start(self, job):
            started.append(job)
            if not isinstance(job, desktop_save.PdfPreparation):
                raise RuntimeError(f"private {source} {secret}")

    monkeypatch.setattr(bridge, "pool", Unavailable())
    replies = []
    bridge.loadFinished.connect(replies.append)
    replies.append(bridge.begin_load("open", False))
    assert started[0].file is started[0].encrypted is started[0].password is None
    assert bridge.loading is None
    replies.append(bridge.begin_save("audit", False, True, False, False))
    assert started[1].password is None and bridge.saving is None
    assert json.loads(bridge.begin_save("pdf", False, False, False, False))["pending"]
    bridge.paint_prepared_pdf({}, "")
    assert bridge.pdf_preparation is bridge.saving is None and not bridge.picking
    assert len(replies) == 3 and all("error" in json.loads(reply) for reply in replies)
    for value in (secret, str(source), "Traceback"):
        assert value not in caplog.text + "".join(replies)
    assert "view" in json.loads(bridge.request('{"op":"view"}'))
    assert list(tmp_path.iterdir()) == [source]

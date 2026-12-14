"""Synthetic documents and the same desktop bridge used by the Qt client."""

import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from openpyxl import Workbook
from pypdf import PdfWriter

import app
from project_auditor import desktop_save, import_worker, vault
from project_auditor.document_review import extract
from project_auditor.files import project
from project_auditor.workspace import Workspace


def workbook(**overrides):
    book = Workbook()
    fields = {**Workspace.pilot().project.model_dump(), **overrides}
    book.active.append(list(fields))
    book.active.append(list(fields.values()))
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def test_read_only_office_contract():
    with pytest.raises(ValueError, match="literal"):
        project("synthetic.xlsx", workbook(name="=1+1"))
    with pytest.raises(ValueError, match="Wrong Office"):
        extract("synthetic.docx", workbook())
    with pytest.raises(ValueError, match="Invalid Office"):
        project("synthetic.xlsx", b"not a workbook")


@pytest.mark.parametrize("part", ["word/embeddings/sample.bin", "word/vBaProject.Bin"])
def test_embedded_parts_are_rejected(part):
    buf = BytesIO()
    Document().save(buf)
    with ZipFile(buf, "a") as parts:
        parts.writestr(part, b"")
    with pytest.raises(ValueError, match="Unsupported Office"):
        extract("sample.docx", buf.getvalue())


def test_office_links_distinguish_static_text_from_external_content():
    doc = Document()
    doc.add_paragraph("Sample")
    for kind in ("hyperlink", "image"):
        buf = BytesIO()
        doc.save(buf)
        with ZipFile(buf, "a") as parts:
            parts.writestr(
                "word/_rels/sample.xml.rels",
                f'<Relationships><Relationship Type="{kind}" '
                'TargetMode="External"/></Relationships>',
            )
        if kind == "hyperlink":
            assert extract("sample.docx", buf.getvalue()) == "Sample"
        else:
            with pytest.raises(ValueError, match="Linked Office"):
                extract("sample.docx", buf.getvalue())


def test_document_retention_and_output_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("PROJECT_AUDITOR_RESTRICTED", "1")
    bridge = app.Bridge(None)
    monkeypatch.delenv("PROJECT_AUDITOR_RESTRICTED")
    assert json.loads(bridge.request('{"op":"view"}'))["view"]["restricted"]
    sample = bridge.workspace.change(
        "task",
        {
            "id": "DOC-8",
            "assignment": {
                "Priority": "High",
                "Status": "Done",
                "Assignee": "Synthetic Reviewer",
            },
        },
    )
    bridge.workspace = sample
    bridge.dirty = True
    file = tmp_path / "limited.audit"
    monkeypatch.setattr(
        app.QFileDialog,
        "getSaveFileName",
        lambda *args: pytest.fail("No picker for blocked formats"),
    )
    for kind in ("xlsx", "json", "html", "pdf", "jira", "csv"):
        output = bridge.request(
            json.dumps(
                {
                    "op": "write",
                    "ru": False,
                    "data": {"kind": kind, "includeAssignees": True},
                }
            )
        )
        assert "Restricted mode" in json.loads(output)["error"]
    assert not list(tmp_path.iterdir())
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(file), "")
    )
    monkeypatch.setattr(bridge, "password", lambda *args: "test passphrase only")
    output = bridge.request(
        json.dumps({"op": "write", "data": {"kind": "audit", "includeDocument": True}})
    )
    assert json.loads(output)["view"]["restricted"]
    copy = vault.unseal(file.read_bytes(), "test passphrase only")
    assert not copy.brief_text and not copy.brief_name and not copy.saved
    assert bridge.workspace == sample and bridge.dirty
    assert sample.saved["DOC-8"].Assignee == "Synthetic Reviewer" and sample.brief_text


def test_desktop_imports_use_worker(tmp_path, monkeypatch):
    bridge = app.Bridge(None)
    path = tmp_path / "synthetic.xlsx"
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(path), "")
    )
    path.write_bytes(workbook())
    assert bridge.read("import").project == bridge.workspace.project
    path = tmp_path / "private-file.docx"
    doc = Document()
    doc.add_paragraph("Executive Summary")
    doc.add_paragraph("Budget: 230,000")
    doc.save(path)
    output = bridge.request('{"op":"brief","ru":false}')
    assert "private-file" not in output and "Budget: 230,000" not in output
    assert bridge.workspace.brief_text == "Executive Summary\nBudget: 230,000"
    before = bridge.workspace
    path = tmp_path / "private-file.pdf"
    doc = PdfWriter()
    doc.add_blank_page(width=100, height=100)
    doc.write(path)
    output = bridge.request('{"op":"brief","ru":false}')
    assert "OCR" in json.loads(output)["error"] and "private-file" not in output
    assert bridge.workspace is before


def test_invalid_snapshot_rejected_before_password(tmp_path, monkeypatch):
    path = tmp_path / "wrong.audit"
    path.write_bytes(b"not an encrypted snapshot")
    bridge = app.Bridge(None)
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(path), "")
    )
    monkeypatch.setattr(
        bridge, "password", lambda *args: pytest.fail("Unexpected password prompt")
    )
    with pytest.raises(ValueError, match="Invalid snapshot"):
        bridge.read("open")
    with path.open("wb") as file:
        file.truncate(vault.LIMIT + 1)
    with pytest.raises(import_worker.ImportRejected):
        bridge.read("open")


def test_parser_failure_is_private(tmp_path, monkeypatch, capfd):
    path = tmp_path / "synthetic-private.docx"
    path.write_bytes(b"sample document with unexpected format")
    bridge = app.Bridge(None)
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(path), "")
    )
    original = bridge.workspace
    output = bridge.request('{"op":"brief","ru":false}')
    assert "Import rejected" in json.loads(output)["error"]
    logs = "".join(capfd.readouterr())
    assert path.name not in output + logs and "sample document" not in output + logs
    assert bridge.workspace is original
    monkeypatch.setattr(import_worker, "TIMEOUT", 0)
    with pytest.raises(import_worker.ImportRejected):
        import_worker.read_complex(".docx", path.read_bytes())


def test_document_finding_limit_preserves_workspace():
    bridge = app.Bridge(None)
    original = bridge.workspace
    result = bridge.request(
        json.dumps(
            {
                "op": "document",
                "ru": False,
                "data": {
                    "name": "Document TXT",
                    "text": "Budget: not declared\n" * 1001,
                },
            }
        )
    )
    assert "1,000" in json.loads(result)["error"]
    assert bridge.workspace is original


def test_desktop_renderer_environment_is_narrow():
    env = {
        "QTWEBENGINE_REMOTE_DEBUGGING": "unused",
        "QTWEBENGINE_DISABLE_SANDBOX": "unused",
        "QTWEBENGINE_CHROMIUM_FLAGS": "unknown --disable-gpu",
        "PROJECT_AUDITOR_RESTRICTED": "1",
    }
    app.configure_renderer(env)
    assert env == {
        "QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu",
        "PROJECT_AUDITOR_RESTRICTED": "1",
    }


def test_save_preserves_concurrent_changes(tmp_path, monkeypatch):
    b = app.Bridge(None)
    b.dirty = True
    target = tmp_path / "existing-private.audit"
    target.write_bytes(b"synthetic old bytes")
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(target), "")
    )

    def password(*args):
        # Simulate another editor saving while the native dialog is open.
        target.write_bytes(b"synthetic replacement")
        return "temporary sample passphrase"

    monkeypatch.setattr(b, "password", password)
    result = b.request('{"op":"write","data":{"kind":"audit"},"ru":false}')
    assert "selection changed" in json.loads(result)["error"]
    assert target.name not in result and target.read_bytes() == b"synthetic replacement"
    assert b.dirty


def test_encrypted_save_checks_changes_since_previous_save(tmp_path, monkeypatch):
    bridge = app.Bridge(None)
    target = tmp_path / "original-private.audit"
    password = "temporary example passphrase"
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *a: (str(target), "")
    )
    monkeypatch.setattr(bridge, "password", lambda *a: password)
    write = '{"op":"write","data":{"kind":"audit","includeDocument":true},"ru":false}'
    assert not json.loads(bridge.request(write))["dirty"]
    assert json.loads(bridge.request('{"op":"checkpoint","data":{"label":"Local"}}'))[
        "dirty"
    ]
    draft = bridge.workspace
    # A failed open must not forget the original file's revision.
    other = tmp_path / "invalid.audit"
    other.write_bytes(b"synthetic invalid file")
    monkeypatch.setattr(app.QFileDialog, "getOpenFileName", lambda *a: (str(other), ""))
    monkeypatch.setattr(bridge, "confirm", lambda: True)
    assert "error" in json.loads(bridge.request('{"op":"open"}'))
    replacement = vault.seal(
        draft.change("checkpoint", {"label": "External"}), password
    )
    target.write_bytes(replacement)
    monkeypatch.setattr(
        bridge, "password", lambda *a: pytest.fail("Unexpected password prompt")
    )
    result = json.loads(bridge.request(write))
    assert "changed outside" in result["error"] and target.name not in result["error"]
    assert target.read_bytes() == replacement
    assert bridge.workspace is draft and bridge.dirty


def test_desktop_rejects_selected_link_and_nonfile(tmp_path, monkeypatch):
    b = app.Bridge(None)
    target = tmp_path / "original.json"
    target.write_bytes(b.workspace.project.model_dump_json().encode())
    before = target.read_bytes()
    selected = tmp_path / "linked.json"
    try:
        selected.symlink_to(target)
    except NotImplementedError:
        pytest.skip("Symlinks not supported")
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows test account has no symbolic link privilege")
        raise

    def picker(*args):
        assert app.QFileDialog.Option.DontResolveSymlinks in args[-1]
        return str(selected), ""

    monkeypatch.setattr(app.QFileDialog, "getOpenFileName", picker)
    monkeypatch.setattr(app.QFileDialog, "getSaveFileName", picker)
    with pytest.raises(import_worker.ImportRejected):
        b.read("import")
    with pytest.raises(app.FileSelectionError):
        b.write("json")
    assert selected.is_symlink() and target.read_bytes() == before
    selected = tmp_path
    with pytest.raises(import_worker.ImportRejected):
        b.read("import")


def test_restricted_network_label_is_rejected_without_storage_access():
    from pathlib import PureWindowsPath

    # PureWindowsPath provides no filesystem operations.
    with pytest.raises(app.FileSelectionError):
        app.selected_file(PureWindowsPath("//example.invalid/share/test.audit"), True)


@pytest.mark.parametrize("ext", [".json", ".csv"])
def test_single_record_byte_budget_is_enforced_at_desktop(tmp_path, monkeypatch, ext):
    b = app.Bridge(None)
    original = b.workspace
    path = tmp_path / ("single" + ext)
    path.write_bytes(b" " * (app.MAX_RECORD_BYTES + 1))
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(path), "")
    )
    response = b.request('{"op":"import","ru":false}')
    assert (
        "Import rejected" in json.loads(response)["error"] and b.workspace is original
    )
    with pytest.raises(ValueError, match="record too large"):
        project(path.name, path.read_bytes())


def test_spreadsheet_labels_stay_literal():
    from project_auditor.files import safe

    assert safe("＋ note") == "'＋ note"
    assert safe("Данные") == "Данные"
    assert safe(-10) == -10


def test_cancellable_parser_reaps_worker(monkeypatch):
    import sys
    from threading import Event, Timer
    from time import monotonic

    stop = Event()
    timer = Timer(0.25, stop.set)
    monkeypatch.setattr(
        import_worker,
        "_command",
        lambda _: [sys.executable, "-c", "import time; time.sleep(8)"],
    )
    started = monotonic()
    timer.start()
    try:
        with pytest.raises(import_worker.ImportStopped):
            import_worker.read_complex(".docx", b"fixture", stop=stop)
    finally:
        timer.cancel()
        timer.join()
    assert monotonic() - started < 5


def test_incomplete_atomic_write_does_not_replace_project(monkeypatch, tmp_path):
    destination = tmp_path / "synthetic.audit"
    previous = b"existing synthetic snapshot"
    destination.write_bytes(previous)
    b = app.Bridge(None)
    initial = b.workspace
    b.dirty = True

    class ShortSave(desktop_save.QSaveFile):
        def write(self, payload):
            return super().write(payload[:2])

    monkeypatch.setattr(desktop_save, "QSaveFile", ShortSave)
    monkeypatch.setattr(app.vault, "seal", lambda *_: b"staged synthetic bytes")
    monkeypatch.setattr(b, "password", lambda *args: "test passphrase only")
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(destination), "")
    )
    reply = json.loads(b.request('{"op":"write","data":{"kind":"audit"},"ru":false}'))
    assert "Could not save" in reply["error"]
    assert destination.read_bytes() == previous
    assert b.workspace is initial and b.dirty
    assert list(tmp_path.iterdir()) == [destination]


def test_snapshot_save_rechecks_bytes_after_commit(tmp_path, monkeypatch):
    destination = tmp_path / "synthetic.audit"
    other = b"another writer"
    bridge = app.Bridge(None)
    bridge.dirty = True

    class InterleavedSave(desktop_save.QSaveFile):
        def commit(self):
            committed = super().commit()
            if committed:
                destination.write_bytes(other)
            return committed

    monkeypatch.setattr(desktop_save, "QSaveFile", InterleavedSave)
    monkeypatch.setattr(app.vault, "seal", lambda *_: b"x" * len(other))
    monkeypatch.setattr(bridge, "password", lambda *args: "test passphrase only")
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(destination), "")
    )
    reply = json.loads(
        bridge.request(
            '{"op":"write","data":{"kind":"audit","includeDocument":true},"ru":false}'
        )
    )
    assert "changed outside" in reply["error"]
    assert destination.read_bytes() == other
    assert bridge.source is None and bridge.dirty
    assert list(tmp_path.iterdir()) == [destination]

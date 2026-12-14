"""Desktop controls and procedures, using only generated cases and temporary files."""

import json
import os
from decimal import Decimal

import pytest

import app
from project_auditor import corporate, vault
from project_auditor.workspace import Workspace

PASS = "temporary test password"


def call(bridge, op, **data):
    return json.loads(bridge.request(json.dumps(dict(op=op, data=data, ru=False))))


@pytest.mark.parametrize("sector", ["subscriptions", "manufacturing"])
def test_sector_templates_start_without_sample_or_personal_data(sector):
    b = app.Bridge(None)
    old = b.workspace.change("checkpoint", {"label": "Earlier review"})
    b.workspace = old
    result = call(
        b, "template", mode="new", sector=sector, name="Test plan", currency="EUR"
    )
    assert result["dirty"] and not result["view"]["demo"]
    w = b.workspace
    assert w.project.name == "Test plan" and w.exchange.source == "EUR"
    assert w.project.industry == corporate.presets(False)[sector]["sector"]
    assert w.project.funding == w.project.price == w.project.b2b == 0
    assert not (w.cohorts or w.actuals or w.history or w.brief_text or w.saved)
    assert w.procedure and len(w.risks) == 1
    assert old.history and old.brief_text and old.cohorts


def test_manufacturing_review_and_custom_rules():
    b = app.Bridge(None)
    loaded = call(b, "template", sector="manufacturing", mode="demo")
    view = loaded["view"]
    assert not loaded["dirty"] and view["demo"]
    assert view["project"]["name"] == "Batch 100"
    assert Decimal(view["months"][0]["Operating"]) == 1600
    assert Decimal(view["comparisons"][1]["ProfitDelta"]) == -1400
    assert {"CTL-ledger_mismatch", "VAR-Sales-2", "VAR-Cost-2"} <= {
        row["ID"] for row in view["issues"]
    }
    assert not b.workspace.cohorts and not b.workspace.brief_text
    original = b.workspace.change("checkpoint", {"label": "Trial"})
    for key in ("CTL-ledger_mismatch", "VAR-Sales-2"):
        original = original.change(
            "task",
            {"id": key, "assignment": {"Priority": "High", "Status": "Done"}},
        )
    b.workspace = original
    fields = dict(view["procedure"], growth_limit="4,25", variance_limit=10)
    fields["title"] = "Review A"
    changed = call(b, "procedure", **fields)
    assert changed["dirty"] and changed["view"]["procedure"]["title"] == "Review A"
    w = b.workspace
    assert w.project.growth_limit == Decimal("4.25")
    assert w.project.variance_limit == 10
    assert w.history == original.history and w.scenarios == original.scenarios
    assert w.actuals == original.actuals and w.risks == original.risks
    assert set(w.saved) == {"CTL-ledger_mismatch"}
    assert vault.unseal(vault.seal(w, PASS), PASS) == w
    for extra in (
        {"variance_limit": "101"},
        {"growth_limit": ""},
        {"name": "Other"},
        {"check": " "},
    ):
        assert "error" in call(b, "procedure", **{**fields, **extra})
        assert b.workspace is w


def test_unknown_or_cancelled_template_keeps_project(monkeypatch):
    b = app.Bridge(None)
    original = b.workspace
    assert "error" in call(b, "template", sector="missing", mode="new")
    assert "error" in call(b, "template", sector="subscriptions", mode="missing")
    b.dirty = True
    monkeypatch.setattr(b, "confirm", lambda: False)
    assert call(b, "template", sector="manufacturing", mode="demo")["cancelled"]
    assert call(b, "restore")["cancelled"]
    assert b.workspace is original and b.dirty


@pytest.mark.parametrize("include,lock", [(True, False), (False, False), (True, True)])
def test_backup_restore_and_session_limits(tmp_path, monkeypatch, include, lock):
    b = app.Bridge(None)
    b.dirty = True
    sample = b.workspace.change("checkpoint", {"label": "Test backup"}).change(
        "task",
        {"id": "DOC-8", "assignment": {"Priority": "High", "Status": "To Do"}},
    )
    b.workspace = sample
    monkeypatch.setattr(b, "password", lambda *args: PASS)
    monkeypatch.setattr(b, "confirm", lambda: True)
    path = tmp_path / "copy.audit"
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(path), "")
    )
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(path), "")
    )
    if lock:
        assert call(b, "lock_session")["view"]["restricted"]
        assert call(b, "lock_session", restricted=False)["view"]["restricted"]
        assert "error" in call(b, "write", kind="json")
    result = call(b, "backup", includeDocument=include)
    assert result["dirty"] and b.workspace is sample
    data = path.read_bytes()
    assert data.startswith(vault.MAGIC) and b"Team Workspace" not in data
    assert list(tmp_path.iterdir()) == [path]
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    assert "never overwrite" in call(b, "backup")["error"]
    with pytest.raises(FileExistsError):
        vault.backup(path, sample, PASS)
    other = b.workspace = Workspace.create(sample.project)
    monkeypatch.setattr(b, "password", lambda *args: "wrong temporary password")
    assert "error" in call(b, "restore")
    assert b.workspace is other
    monkeypatch.setattr(b, "password", lambda *args: PASS)
    restored = call(b, "restore")
    assert restored["dirty"] and restored["view"]["restricted"] == lock
    assert path.read_bytes() == data and b.workspace.history == sample.history
    assert bool(b.workspace.brief_text) == (include and not lock)
    assert bool(b.workspace.saved) == (include and not lock)
    assert b.workspace.project == sample.project
    # Even explicitly including every field must not replace the backup used for restore.
    assert "new name" in call(b, "write", kind="audit", includeDocument=True)["error"]
    assert path.read_bytes() == data and b.dirty


def test_cancel_invalid_or_failed_backup(tmp_path, monkeypatch):
    b = app.Bridge(None)
    sample = b.workspace
    monkeypatch.setattr(b, "password", lambda *args: PASS)
    selected = ""
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (selected, "")
    )
    assert call(b, "backup")["cancelled"]
    selected = str(tmp_path / "copy.txt")
    assert "error" in call(b, "backup")
    assert not list(tmp_path.iterdir())
    selected = str(tmp_path / "new")

    def fail(_):
        raise OSError("Temporary storage problem")

    monkeypatch.setattr(os, "fsync", fail)
    assert "not verified" in call(b, "backup")["error"]
    assert b.workspace is sample
    assert not list(tmp_path.iterdir())


def test_backup_does_not_replace_file_created_just_before_publish(
    tmp_path, monkeypatch
):
    target = tmp_path / "backup.audit"
    other = b"existing synthetic file"
    operation = "rename" if os.name == "nt" else "link"
    publish = getattr(os, operation)

    def collision(staging, selected):
        assert not target.exists()
        target.write_bytes(other)
        return publish(staging, selected)

    monkeypatch.setattr(os, operation, collision)
    with pytest.raises(FileExistsError):
        vault.backup(target, Workspace.pilot(), PASS)
    assert target.read_bytes() == other
    assert list(tmp_path.iterdir()) == [target]


def test_backup_rejects_trailing_storage_bytes(tmp_path, monkeypatch):
    destination = tmp_path / "synthetic.audit"
    sync = os.fsync

    def extra_byte(fd):
        # A storage fault must fail verification even with an intact prefix.
        assert os.write(fd, b"x") == 1
        sync(fd)

    monkeypatch.setattr(os, "fsync", extra_byte)
    with pytest.raises(OSError, match="Backup verification failed"):
        vault.backup(destination, Workspace.pilot(), PASS)
    assert not list(tmp_path.iterdir())

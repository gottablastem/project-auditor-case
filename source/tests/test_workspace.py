from decimal import Decimal
from io import BytesIO

import pytest
from cryptography.exceptions import InvalidTag
from openpyxl import load_workbook

from project_auditor.vault import seal, unseal
from project_auditor.workspace import Workspace


def test_encrypted_copy():
    workspace = Workspace.pilot()
    password = "sample passphrase only"
    blob = seal(workspace, password)
    assert b"Team Workspace" not in blob and blob != seal(workspace, password)
    assert unseal(blob, password) == workspace
    with pytest.raises(InvalidTag):
        unseal(blob, "wrong passphrase")
    with pytest.raises(InvalidTag):
        unseal(blob[:-1] + bytes([blob[-1] ^ 1]), password)
    with pytest.raises(ValueError):
        seal(workspace, "short")
    with pytest.raises(ValueError):
        unseal(b"wrong format", password)


def test_project_isolation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    pilot = Workspace.pilot()
    task = dict(Priority="High", Status="Done", Assignee="Team")
    edited = pilot.change("task", dict(id="FIN-business_sales", assignment=task))
    updated = edited.change(
        "project", dict(edited.project.model_dump(), name="Forecast")
    )
    assert not pilot.saved and updated.saved["FIN-business_sales"].Status == "Done"
    corrected = updated.change(
        "project", dict(updated.project.model_dump(), business_sales=9000)
    )
    assert "FIN-business_sales" not in corrected.saved
    assert corrected.analysis(False)["inactiveAssignments"][0]["Assignee"] == "Team"
    assert not list(tmp_path.iterdir())
    clean = Workspace.create(pilot.project)
    assert not clean.brief_text and not clean.risks
    with pytest.raises(ValueError):
        pilot.change("scenario", dict(case="Base", inputs={}))
    with pytest.raises(ValueError):
        pilot.change("risk", dict(risk=pilot.risks[0].model_dump()))
    assert len(pilot.change("delete", dict(previous="R01")).risks) == 3
    assert not pilot.change("document", dict(name="", text="")).findings()[0]


def test_converted_exports():
    p = Workspace.pilot().change("currency", {"target": "RUB", "rate": "90"})
    assert p.analysis(True)["variance"] == Decimal("675111.60")
    assert (
        load_workbook(BytesIO(p.download("xlsx", True)))["План"]["A2"].value == 31275558
    )
    assert b"Executive review" in p.download("html", False)
    assert b"RUB" in p.download("csv", False)
    assert b"Related Finding" in p.download("jira", True)
    assert b"USD" in p.download("json", True)


def test_failed_change_preserves_original():
    pilot = Workspace.pilot()
    before = pilot.model_dump_json()
    with pytest.raises(ValueError):
        pilot.change(
            "scenario",
            {
                "case": "Base",
                "inputs": dict(pilot.scenarios["Base"].model_dump(), growth=101),
            },
        )
    assert before == pilot.model_dump_json()
    with pytest.raises(ValueError, match="Currency locked"):
        pilot.change("project", dict(pilot.project.model_dump(), currency="EUR"))
    new = Workspace.create(pilot.project).change(
        "project", dict(pilot.project.model_dump(), months=1, currency="EUR")
    )
    assert new.exchange.target == "EUR"
    assert all(len(m["months"]) == 1 for m in new.analysis(False)["models"].values())

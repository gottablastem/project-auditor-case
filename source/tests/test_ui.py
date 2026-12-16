"""Exercise the actual Qt WebEngine page and its native bridge without a server."""

import json
import os
import time
from pathlib import Path

import pytest

import app
from project_auditor import desktop_load, desktop_save

# isort: split
from PySide6.QtCore import QEventLoop, QTimer

os.environ.setdefault("QT_QPA_PLATFORM", "windows" if os.name == "nt" else "offscreen")


def pause(ms=30):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.fixture(scope="module")
def window(tmp_path_factory):
    qt = app.QApplication.instance() or app.QApplication([])
    app.configure_desktop(qt)
    prefs = tmp_path_factory.mktemp("desktop-settings") / "settings.ini"
    original = app.QSettings
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            app, "QSettings", lambda *_: original(str(prefs), original.Format.IniFormat)
        )
        w = app.Window()
    w.show()
    assert w.profile.isOffTheRecord()
    assert qt.desktopFileName() == "project-auditor"
    assert not w.windowIcon().pixmap(16, 16).isNull()
    yield w
    w.bridge.dirty = False
    w.close()
    qt.processEvents()


def evaluate(window, script):
    result = []
    window.browser.runJavaScript(script, result.append)
    for _ in range(150):
        if result:
            return result[0]
        pause(10)
    pytest.fail("Renderer timeout")


def ready(window):
    start = time.monotonic()
    while time.monotonic() - start < 15:
        if evaluate(
            window, "!!document.querySelector('main h1') && !busy && !savingPref"
        ):
            return
        pause(40)
    pytest.fail("Application did not render")


def perform(w, script):
    evaluate(w, script)
    pause()
    ready(w)


def resize_viewport(w, width, height):
    w.resize(width, height)
    until = time.monotonic() + 5
    # Qt can round the logical viewport by up to two pixels at fractional scaling.
    condition = f"""Math.abs(innerWidth - {width}) <=
        (Number.isInteger(devicePixelRatio) ? 0 : 2)"""
    while time.monotonic() < until and not evaluate(w, condition):
        pause(35)
    assert evaluate(w, condition)


def capture(w, name):
    if folder := os.environ.get("AUDITOR_SCREENSHOTS"):
        pause(850)
        assert w.grab().save(str(Path(folder) / (name + ".png")))


def test_navigation(window):
    w = window
    ready(w)
    assert evaluate(w, "state.issues.length") == 10
    assert evaluate(w, "document.querySelectorAll('figure polyline').length") == 2
    perform(w, "document.querySelectorAll('#chart nav button')[2].click()")
    assert evaluate(w, "document.querySelectorAll('rect.bar').length") == 12
    for width, lang in [(1380, "ru"), (390, "ru"), (1380, "en"), (390, "en")]:
        resize_viewport(w, width, 900)
        if evaluate(w, "document.documentElement.lang") != lang:
            perform(w, "$('[data-do=language]').click()")
            perform(w, "$('[data-do=theme]').click()")
        for i in range(11):
            perform(w, f"navigate({i})")
            assert evaluate(w, "document.querySelector('main h1').innerText")
            assert evaluate(w, "document.documentElement.scrollWidth<=innerWidth+1"), (
                width,
                lang,
                i,
            )
            if i == 2:
                assert evaluate(w, "document.querySelectorAll('polyline').length") == 3
            if i == 4:
                assert evaluate(w, "document.querySelector('details').open")
            capture(w, f"{lang}-{width}-{i}")


def test_overview_shortcuts(window):
    """The numbers on the overview should match the filtered destination."""
    w = window
    ready(w)
    resize_viewport(w, 1380, 900)
    perform(w, "navigate(0)")
    assert evaluate(
        w,
        """(() => {
            const amount = $('.metrics [data-key=Flow] dd');
            const statement = $('.statement').getBoundingClientRect();
            const chart = $('#chart').getBoundingClientRect();
            return amount.textContent === money(state.summary.Flow)
                && $('.flowNote dd').textContent === money(state.months.at(-1).Cash)
                && amount.getBoundingClientRect().bottom <= $('.flowNote').getBoundingClientRect().top
                && statement.right <= chart.left && chart.right <= innerWidth
                && Math.abs(statement.top - chart.top) < 1;
        })()""",
    )
    perform(w, "$('.budget.over').click()")
    assert evaluate(w, "modal.open && modal.textContent.includes('CTL-over_budget')")
    perform(w, "modal.close()")
    for scope, rows in [
        ("Confirmed", ".ledgerRow"),
        ("Critical", ".item"),
        ("Open", ".item"),
    ]:
        perform(w, "navigate(0)")
        link = f".reviewLink[data-scope={scope}]"
        count = evaluate(w, f"Number($('{link} strong').textContent)")
        perform(w, f"$('{link}').click()")
        assert evaluate(w, "document.activeElement === $('main h1')")
        assert evaluate(w, f"document.querySelectorAll('main {rows}').length") == count
        if scope == "Critical":
            assert evaluate(w, "$('[name=status]').value") == scope
            perform(w, "status='Active';render()")
        else:
            assert evaluate(w, "$('.segment [aria-pressed=true]').dataset.arg") == scope
            perform(w, "$('.segment [data-arg=All]').click()")
            assert evaluate(
                w, "document.activeElement === $('.segment [aria-pressed=true]')"
            )


def test_compact_figures_and_chart_keys(window):
    w = window
    ready(w)
    resize_viewport(w, 390, 844)
    perform(w, "navigate(0)")
    assert evaluate(
        w,
        """['Revenue','Expenses','Operating','Flow'].every(key => {
            const amount = $('.metrics [data-key='+key+'] dd');
            return amount.textContent === money(state.summary[key])
                && amount.scrollWidth <= amount.clientWidth + 1
                && amount.clientHeight < 2 * parseFloat(getComputedStyle(amount).lineHeight);
        })""",
    )
    perform(
        w,
        "$('figure').focus();$('figure').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight'}))",
    )
    assert evaluate(
        w,
        "!$('figure output').hidden && $('figure output').textContent.includes(money(state.months[1].Revenue))",
    )
    perform(w, "navigate(1)")
    assert evaluate(
        w,
        """['Actual', 'Expected', 'Deviation'].every((key, i) => {
            const label = $('.ledgerRow').querySelectorAll('.amount small')[i];
            return label.textContent === t(key) && label.offsetHeight > 0;
        })""",
    )


def test_audit_register_and_compact_drawer(window):
    """Inspect one row at a time; the compact drawer shows the same evidence."""
    w = window
    ready(w)
    resize_viewport(w, 1440, 900)
    perform(w, "navigate(1)")
    assert evaluate(
        w,
        """(() => {
            const panel = $('.inspector').getBoundingClientRect();
            const ledger = $('.ledger').getBoundingClientRect();
            return panel.width > 0 && ledger.width > 0 && panel.left >= ledger.right
                && panel.right <= innerWidth && panel.top <= ledger.top && panel.bottom > ledger.top;
        })()""",
    )
    perform(
        w,
        """$('.ledgerRow').focus();
        $('.ledgerRow').dispatchEvent(new KeyboardEvent(
            'keydown', {key:'ArrowDown', bubbles:true}
        ));""",
    )
    assert evaluate(
        w,
        """document.activeElement === document.querySelectorAll('.ledgerRow')[1]
        && document.activeElement.matches('[aria-current=true]')
        && $('.inspector .evidenceMeta small').textContent === document.activeElement.title
        && $('.inspector h2').textContent === document.activeElement.querySelector('.subject').firstChild.textContent""",
    )
    perform(w, "$('.inspector [data-do=finding]').click()")
    assert evaluate(w, "modal.open && $('.evidencePager').textContent.includes('2 /')")
    perform(w, "$('.evidencePager [data-do=finding]').click()")
    assert evaluate(
        w,
        "$('dialog .evidenceMeta small').textContent === $('.ledgerRow').title",
    )
    perform(w, "modal.close()")
    resize_viewport(w, 390, 844)
    perform(w, "navigate(1)")
    assert evaluate(w, "innerWidth === 390 && !$('.inspector').clientWidth")
    perform(w, "$('.ledgerRow').click()")
    assert evaluate(
        w,
        """modal.open && !$('.inspector').clientWidth &&
        $('dialog .evidenceMeta small').textContent === $('.ledgerRow').title""",
    )
    perform(w, "modal.close()")


def test_controls(window):
    w = window
    ready(w)
    perform(w, "navigate(0);currency()")
    perform(
        w,
        "const box=$('[name=target]');box.value='RUB';box.onchange();$('[name=rate]').value='90';$('form').requestSubmit()",
    )
    assert evaluate(w, "state.rate.target") == "RUB"
    assert w.bridge.workspace.exchange.rate == 90
    perform(
        w,
        "navigate(2);editor('scenario');$('[name=units]').value='201';$('form').requestSubmit()",
    )
    assert w.bridge.workspace.scenarios["Base"].units == 201
    perform(
        w,
        "navigate(5);$('.item').click();$('[name=Assignee]').value='Finance';$('form').requestSubmit()",
    )
    assert w.bridge.workspace.saved["FIN-business_sales"].Assignee == "Finance"
    perform(
        w,
        "navigate(3);$('.item').click();$('[name=Owner]').value='Team';$('form').requestSubmit()",
    )
    assert any(r.Owner == "Team" for r in w.bridge.workspace.risks)
    perform(
        w,
        "navigate(0);editor('project');$('[name=name]').value='<img src=x>'; $('form').requestSubmit()",
    )
    assert evaluate(w, "$('h1').textContent") == "<img src=x>"
    assert not evaluate(w, "!!$('main img')")
    assert evaluate(w, "location.protocol") == "about:"


def test_financial_policy_editor(window, monkeypatch):
    ready(window)
    was_ru = evaluate(window, "ru")
    with monkeypatch.context() as patch:
        patch.setattr(window.bridge, "workspace", app.Workspace.pilot())
        patch.setattr(window.bridge, "dirty", False)
        perform(window, "ru=true; run('view')")
        perform(
            window,
            """navigate(0); $('main [data-do=project]').click();
            $('[data-do=tab][data-arg="3"]').click();
            $('[name=budget_tolerance]').value='4,25';
            $('[name=margin_drop_limit]').value='1,5';
            $('[name=runway_min]').value='13'; $('form').requestSubmit()""",
        )
        assert evaluate(
            window, "$('[name=runway_min]').getAttribute('aria-invalid') == 'true'"
        )
        assert window.bridge.workspace.project.budget_tolerance == 0
        perform(window, "$('[name=runway_min]').value='3'; $('form').requestSubmit()")
        assert window.bridge.workspace.project.runway_min == 3
        assert window.bridge.workspace.project.budget_tolerance == 4.25
        assert not evaluate(
            window, "state.issues.some(f => f.ID === 'CTL-over_budget')"
        )
        assert evaluate(window, "state.issues.some(f => f.ID === 'VAR-Margin-1')")
        perform(window, "navigate(7)")
        assert evaluate(window, "$('main').textContent.includes('Операционная маржа')")
        perform(window, "ru=false; run('view')")
        assert evaluate(window, "$('main').textContent.includes('Operating margin')")
    perform(window, f"ru={json.dumps(was_ru)}; navigate(0); run('view')")


def test_validation_does_not_echo_unknown_keys(window):
    data = window.bridge.workspace.project.model_dump(mode="json")
    data["private-field@example.invalid"] = "private content"
    reply = window.bridge.request(
        json.dumps({"op": "project", "ru": False, "data": data})
    )
    assert json.loads(reply) == {"error": "Check input values", "field": None}


def test_native_password_prompt(window, tmp_path, monkeypatch):
    ready(window)
    captured = []
    values = iter(
        (" " * 12, "temporary test password", "temporary test password", None)
    )
    timer = QTimer()

    def answer():
        dialog = app.QApplication.activeModalWidget()
        if not isinstance(dialog, app.QInputDialog):
            return
        editor = dialog.findChild(app.QLineEdit)
        if editor is None:
            dialog.reject()
            return
        captured.append((editor.echoMode(), editor.inputMethodHints()))
        value = next(values, None)
        if value is None:
            dialog.reject()
        else:
            dialog.setTextValue(value)
            dialog.accept()

    path = tmp_path / "synthetic.audit"
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(path), "")
    )
    timer.timeout.connect(answer)
    timer.start(20)
    try:
        result = window.bridge.request(
            '{"op":"write","data":{"kind":"audit"},"ru":false}'
        )
        assert "nonblank" in json.loads(result)["error"] and not path.exists()
        assert window.bridge.password(True) == "temporary test password"
        with pytest.raises(app.Cancelled):
            window.bridge.password()
    finally:
        timer.stop()
        # The offscreen Qt plugin has no window manager to restore focus.
        if app.QApplication.platformName() == "offscreen":
            window.activateWindow()
            window.setFocus()
            pause()
    assert len(captured) == 4
    hints = app.Qt.InputMethodHint
    for echo, flags in captured:
        assert echo == app.QLineEdit.Password
        for flag in (
            hints.ImhHiddenText,
            hints.ImhSensitiveData,
            hints.ImhNoPredictiveText,
        ):
            assert flag in flags


def test_linux_picker_leaves_shared_qt_history_intact(window, tmp_path):
    """Use real modal Qt pickers with a synthetic shared settings store."""
    import sys

    if sys.platform != "linux" or app.QApplication.platformName() != "offscreen":
        pytest.skip("Linux Qt widget dialog in an isolated offscreen session")
    fmt, scope = app.QSettings.Format.NativeFormat, app.QSettings.Scope.UserScope
    original = Path(app.QSettings(scope, "Project Auditor").fileName()).parent
    folder = tmp_path / "synthetic-project-folder"
    folder.mkdir()
    source = folder / "test.audit"
    source.touch()
    timer = QTimer()
    dialog_count = 0

    def choose():
        nonlocal dialog_count
        dialog = app.QApplication.activeModalWidget()
        if isinstance(dialog, app.QMessageBox):
            dialog.reject()
        if not isinstance(dialog, app.QFileDialog):
            return
        dialog_count += 1
        dialog.setDirectory(str(folder))
        editor = dialog.findChild(app.QLineEdit, "fileNameEdit")
        if dialog_count == 1 and editor is not None:
            # selectFile() can leave an already focused filename field unchanged.
            editor.setText(source.name)
            dialog.accept()
        else:
            dialog.reject()

    timer.timeout.connect(choose)
    app.QSettings.setPath(fmt, scope, str(tmp_path))
    try:
        shared = app.QSettings(scope, "QtProject")
        shared.setValue("FileDialog/history", ["file:///other-app"])
        shared.setValue("FileDialog/lastVisited", "file:///other-app")
        shared.setValue("OtherApp/choice", "keep")
        shared.sync()
        store = Path(shared.fileName())
        before = store.read_bytes()
        timer.start(30)
        assert window.bridge.pick_file("open") == source
        settings = app.QSettings("Project Auditor", "Desktop")
        assert app.Preferences(settings).write("motion", "reduced")
        with pytest.raises(app.Cancelled):
            window.bridge.pick_output("audit")
        with pytest.raises(app.Cancelled):
            window.bridge.pick_backup()
        assert dialog_count == 3
        reopened = app.QSettings("Project Auditor", "Desktop")
        assert Path(reopened.fileName()).parent.parent == tmp_path
        assert app.Preferences(reopened).read()["motion"] == "reduced"
        assert app.Preferences(reopened).write("sidebar", "compact")
        assert store.read_bytes() == before
        assert app.QSettings(scope, "QtProject").fileName() == str(store)
    finally:
        timer.stop()
        app.QSettings.setPath(fmt, scope, str(original))
        window.activateWindow()
        window.setFocus()
        pause()


def test_real_qt_dotted_output_and_backup(window, tmp_path, monkeypatch):
    """Drive the actual QFileDialog and WebChannel; only the test password is stubbed."""
    import sys

    if sys.platform != "linux" or app.QApplication.platformName() != "offscreen":
        pytest.skip("This probe drives the Linux Qt widget dialog, not an OS portal")
    w = window
    ready(w)
    source = w.bridge.source
    folder = tmp_path / "project.v2"
    folder.mkdir()
    secret = "synthetic example password"
    monkeypatch.setattr(w.bridge, "password", lambda *_: secret)
    seen = []

    def choose():
        dialog = app.QApplication.activeModalWidget()
        if isinstance(dialog, app.QMessageBox):
            dialog.reject()
        if not isinstance(dialog, app.QFileDialog):
            return
        dialog.setDirectory(str(folder))
        editor = dialog.findChild(app.QLineEdit, "fileNameEdit")
        if editor is None or len(seen) >= 2:
            dialog.reject()
            return
        seen.append(dialog.selectedNameFilter())
        editor.setText("отчёт 14.12")
        dialog.accept()

    timer = QTimer()
    timer.timeout.connect(choose)
    timer.start(40)
    try:
        perform(w, "run('write', {kind:'json'})")
        perform(w, "run('backup', {includeDocument:true})")
    finally:
        timer.stop()
        # The offscreen plugin has no window manager to restore keyboard focus.
        w.activateWindow()
        w.setFocus()
        pause()
    assert len(seen) == 2 and "*.json" in seen[0] and "*.audit" in seen[1]
    data = (folder / "отчёт 14.12.json").read_bytes()
    assert app.Project.model_validate_json(data) == w.bridge.workspace.project
    backup = (folder / "отчёт 14.12.audit").read_bytes()
    assert app.vault.unseal(backup, secret) == w.bridge.workspace
    assert len(list(folder.iterdir())) == 2
    assert w.bridge.source is source and w.bridge.saving is None
    assert not evaluate(w, "JSON.stringify(state).includes('отчёт 14.12')")


def test_native_save_and_open(window, tmp_path, monkeypatch):
    ready(window)
    file = tmp_path / "local.audit"
    bridge = window.bridge
    original = app.Workspace.pilot()
    monkeypatch.setattr(bridge, "workspace", original)
    monkeypatch.setattr(bridge, "dirty", True)
    monkeypatch.setattr(bridge, "password", lambda *args: "test passphrase only")
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(file), "")
    )
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(file), "")
    )
    perform(window, "$('[data-do=save]').click()")
    assert evaluate(window, "!$('[name=includeDocument]').checked")
    perform(window, "$('dialog [data-do=write]').click()")
    stripped = bridge.read("open")
    assert not stripped.brief_text and not stripped.brief_name
    assert stripped.project == original.project
    assert bridge.workspace == original and bridge.dirty
    if os.name == "posix":
        assert file.stat().st_mode & 0o777 == 0o600
    perform(window, "$('[data-do=save]').click();$('[name=includeDocument]').click()")
    perform(window, "$('dialog [data-do=write]').click()")
    assert not bridge.dirty and file.read_bytes().startswith(b"PAUD")
    assert bridge.read("open") == original
    assert len(list(tmp_path.iterdir())) == 1


def test_restricted_view_and_native_boundary(window, monkeypatch):
    ready(window)
    browser = window.browser
    assert not browser.initial_load
    assert not browser.acceptNavigationRequest(app.QUrl("about:blank"), None, True)
    assert not browser.chooseFiles()
    assert not window.acceptDrops()
    for setting in (
        "NavigateOnDropEnabled",
        "PluginsEnabled",
        "PdfViewerEnabled",
        "WebGLEnabled",
        "ReadingFromCanvasEnabled",
        "BackForwardCacheEnabled",
        "AllowRunningInsecureContent",
        "AllowGeolocationOnInsecureOrigins",
        "AllowWindowActivationFromJavaScript",
    ):
        assert not window.settings().testAttribute(
            getattr(app.QWebEngineSettings, setting)
        )
    with monkeypatch.context() as context:
        context.setattr(window.bridge, "restricted", True)
        perform(window, "ru=false;run('view')")
        perform(window, "navigate(6);$('main [data-arg=xlsx]').click()")
        assert evaluate(window, 'modal.textContent.includes("Restricted mode")')
        assert evaluate(window, "!modal.querySelector('[data-do=export]')")
        perform(window, "modal.querySelector('[data-do=save]').click()")
        assert evaluate(window, "!modal.querySelector('[name=includeDocument]')")
        assert evaluate(window, 'modal.textContent.includes("Restricted mode")')
        perform(window, "modal.close()")
    perform(window, "run('view')")


def test_theme_contrast_in_overlays(window):
    ready(window)
    for mode in ("true", "false"):
        perform(window, f"dark={mode};navigate(4);currency()")
        assert evaluate(
            window,
            """(()=>{
          const luminance = (css) => {
            const rgb=css.match(/\\d+/g).slice(0,3).map(n=>Number(n)/255).map(v=>v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4);
            return .2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2]
          };
          return ['dialog','details[open] summary','dialog select','dialog option'].every(selector=>{
            const style=getComputedStyle(document.querySelector(selector));
            const a=luminance(style.color),b=luminance(style.backgroundColor);
            return (Math.max(a,b)+.05)/(Math.min(a,b)+.05)>=4.5;
          });
        })()""",
        )
        perform(window, "modal.close()")


def test_validation_in_forms(window):
    w = window
    ready(w)
    perform(w, "ru=true; run('view')")
    original = w.bridge.workspace.project.budget
    perform(w, "navigate(0);editor('project')")
    for s in ("17,000", "17.000"):
        perform(w, f"""$('[name=budget]').value='{s}';$('form').requestSubmit()""")
        assert "17000,50" in evaluate(w, "$('#error').textContent")
        assert w.bridge.workspace.project.budget == original
    perform(w, "$('[name=budget]').value='17 000,50'; $('form').requestSubmit()")
    assert w.bridge.workspace.project.budget == 17000.5
    perform(
        w,
        "currency();$('[name=target]').value='RUB';$('[name=target]').onchange();$('[name=rate]').value='90,125';$('form').requestSubmit()",
    )
    assert w.bridge.workspace.exchange.rate == 90.125
    perform(
        w,
        "editor('project');$('[name=months]').value='60';$('[name=growth]').value='100';$('form').requestSubmit()",
    )
    assert "триллион" in evaluate(w, "$('#error').textContent")
    perform(
        w,
        "modal.close();navigate(3);$('.item').click();$('[name=ID]').value=state.risks[1].ID;$('form').requestSubmit()",
    )
    assert "уникальный" in evaluate(w, "$('#error').textContent")
    perform(w, "modal.close();navigate(5);$('[data-arg=jira]').click()")
    assert "email" in evaluate(w, "modal.textContent")
    assert evaluate(w, "!$('[name=includeAssignees]').checked")
    perform(w, "modal.close()")


def test_attach_then_replace(window, tmp_path, monkeypatch):
    w = window
    ready(w)
    path = tmp_path / "brief.txt"
    path.write_bytes("Бюджет: 1.000".encode("cp1251"))
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(path), "")
    )
    perform(w, "navigate(4);run('document',{name:'',text:''})")
    perform(w, "$('[data-do=brief]').click()")
    assert w.bridge.workspace.brief_text == "Бюджет: 1.000"
    assert not evaluate(w, "modal.open")
    perform(w, "$('[data-do=brief]').click()")
    assert evaluate(w, "modal.open && !!$('[data-do=docgo]')")
    perform(w, "modal.close()")


def test_performance_workflow(window, tmp_path, monkeypatch):
    from pypdf import PdfReader

    w = window
    ready(w)
    w.bridge.workspace = app.Workspace.pilot()
    perform(w, "ru=true;run('view')")
    perform(
        w,
        "navigate(8);$('[data-do=checkpoint]').click();$('[name=label]').value='Baseline';$('form').requestSubmit()",
    )
    assert w.bridge.workspace.history[0].label == "Baseline"
    perform(
        w,
        "navigate(7);editActual(1);$('[name=price]').value='45,00';$('form').requestSubmit()",
    )
    assert w.bridge.workspace.actuals[1].price == 45
    perform(w, "navigate(8)")
    assert "VAR-Sales-1" in evaluate(w, "$('main').textContent")
    perform(
        w,
        "navigate(9);editCohort('B2C');$('[name=churn]').value='0';$('form').requestSubmit()",
    )
    assert evaluate(w, "state.economics[1].LTV===null")
    perform(
        w, "document.dispatchEvent(new KeyboardEvent('keydown',{ctrlKey:true,key:'k'}))"
    )
    assert evaluate(w, "modal.open")
    perform(w, "$('[data-do=jump][data-arg=\"6\"]').click()")
    assert evaluate(w, "page===6")
    path = tmp_path / "report.pdf"
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(path), "")
    )
    w.bridge.write("pdf")
    doc = PdfReader(path)
    assert len(doc.pages) == 1
    assert "Workspace" in doc.pages[0].extract_text()


def test_workspace_interactions(window):
    w = window
    ready(w)
    w.bridge.workspace = app.Workspace.pilot()
    perform(w, "ru=true;run('view')")
    perform(w, "navigate(0);$('[data-do=expand]').click()")
    assert evaluate(w, "$('#chart').classList.contains('expanded')")
    perform(w, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))")
    assert not evaluate(w, "document.body.classList.contains('viewing')")
    perform(w, "$('main .sort').click();$('main .sort').click()")
    assert evaluate(w, "$('tbody td').textContent") == "03"
    perform(
        w,
        "openSearch();$('#jump').value='FIN-revenue';$('#jump').oninput();$('dialog [data-do=finding]').click()",
    )
    assert evaluate(w, "modal.classList.contains('findingPanel')")
    perform(w, "$('dialog [data-do=task]').click()")
    assert evaluate(w, "activeId") == "FIN-revenue"
    perform(w, "modal.close();navigate(3);$('[data-do=cell]:enabled').click()")
    assert evaluate(w, "document.querySelectorAll('main .item').length") == 2
    perform(w, "$('[data-arg=residual]').click()")
    assert evaluate(w, "document.querySelectorAll('main .item').length") == 4
    perform(w, "navigate(2);$('[data-arg=limits]').click()")
    assert evaluate(w, "!$('[name=stress_step]').closest('[data-section]').hidden")
    perform(w, "$('[name=stress_step]').value='20';$('form').requestSubmit()")
    assert w.bridge.workspace.project.stress_step == 20
    assert evaluate(w, "$('.tornado').innerText.includes('20%')")
    perform(
        w,
        "editor('project');$('[name=price]').value='18,000';$('form').requestSubmit()",
    )
    assert evaluate(w, "$('[name=price]').getAttribute('aria-invalid')") == "true"
    assert evaluate(w, "!$('[name=price]').closest('[data-section]').hidden")
    perform(w, "modal.close()")


def test_profit_bridge_and_local_fonts(window):
    w = window
    ready(w)
    w.bridge.workspace = app.Workspace.pilot()
    perform(w, "ru=true;run('view')")
    perform(w, "navigate(7)")
    evaluate(
        w,
        """window.testFonts = 'loading';
        document.fonts.load('575 24px Onest', 'Finance Финансы Ёё № ₽ − $')
          .then(() => window.testFonts = 'loaded', () => window.testFonts = 'failed');
        true""",
    )
    for _ in range(50):
        if evaluate(w, "window.testFonts !== 'loading'"):
            break
        pause(20)
    assert evaluate(w, "window.testFonts === 'loaded'")
    assert evaluate(
        w,
        """(() => {
            const fonts = [...document.fonts];
            const amount = $('.bridgeTotals dd');
            const probe = document.createElement('span');
            probe.style.cssText = 'position:fixed;visibility:hidden;white-space:nowrap';
            amount.append(probe);
            const widths = Array.from('0123456789', digit => {
                probe.textContent = digit.repeat(5);
                return probe.getBoundingClientRect().width;
            });
            probe.remove();
            return fonts.length === 1 && fonts[0].family === 'Onest' &&
                fonts[0].status === 'loaded' &&
                document.fonts.check('575 24px Onest', 'Finance Финансы Ёё № ₽ − $') &&
                [$('main h1'), amount, $('select')].every(node =>
                    getComputedStyle(node).fontFamily.startsWith('Onest')) &&
                Math.min(...widths) > 0 && Math.max(...widths) - Math.min(...widths) < .1;
        })()""",
    )
    assert evaluate(w, "$('#bridge').textContent.includes('393,60')")
    perform(
        w,
        "const periodBox=$('[name=bridgeMonth]');periodBox.value='1';periodBox.dispatchEvent(new Event('change',{bubbles:true}))",
    )
    assert evaluate(
        w, "$('#bridge').textContent.replace(/\\s/g,'').includes('-1150,00')"
    )
    assert evaluate(w, "$('#bridge').querySelectorAll('strong.loss').length") == 4

    assert evaluate(w, "$('.monthLink[aria-pressed=true]').dataset.arg") == "1"
    zero = evaluate(w, "$('.bridge').style.getPropertyValue('--zero')")
    perform(w, "$('.monthLink[data-arg=\"3\"]').click()")
    assert evaluate(w, "$('[name=bridgeMonth]').value") == "3"
    assert evaluate(w, "$('#bridge').textContent.includes('393,60')")
    assert evaluate(w, "$('.bridge').style.getPropertyValue('--zero')") == zero
    perform(w, "dark=!dark;render()")
    assert evaluate(w, "$('.monthLink[aria-pressed=true]').dataset.arg") == "3"


def test_responsive_navigation(window):
    w = window
    ready(w)
    resize_viewport(w, 1380, 900)

    def settled_edge():
        # Check both tracks even mid-transition, without timing a specific frame.
        until = time.monotonic() + 5
        while time.monotonic() < until:
            edges = evaluate(
                w,
                """(() => {
                    const main = $('main').getBoundingClientRect();
                    const moving = $('#workspace').getAnimations().some(
                        a => a.transitionProperty === 'grid-template-columns') ||
                        rail.getAnimations().some(a => a.transitionProperty === 'width');
                    return JSON.stringify([rail.getBoundingClientRect().right, main.left,
                                           main.right, document.documentElement.clientWidth, moving]);
                })()""",
            )
            edge, left, right, viewport, moving = json.loads(edges)
            assert edge <= left + 1 and abs(right - viewport) < 1
            if not moving:
                assert abs(edge - left) < 1
                return left
            pause(25)
        pytest.fail("Navigation did not settle")

    enter = (
        "rail.dispatchEvent(new PointerEvent('pointerenter', {pointerType:'mouse'}))"
    )
    leave = (
        "rail.dispatchEvent(new PointerEvent('pointerleave', {pointerType:'mouse'}))"
    )
    perform(w, "modal.close();navigate(0);pinRail(false);" + leave)
    compact = settled_edge()
    assert evaluate(
        w,
        """!$('#chapterBar') && !rail.classList.contains('expanded')
         && rail.getBoundingClientRect().left === 0
         && $('.intro').getBoundingClientRect().left === $('header .product').getBoundingClientRect().left
         && $('.metrics [data-key=investment] dd').textContent === money(state.amounts.investment)""",
    )
    before = evaluate(w, "$('.intro').getBoundingClientRect().left")
    perform(w, enter)
    expanded = settled_edge()
    assert expanded > compact
    assert evaluate(w, "rail.classList.contains('expanded')")
    perform(w, "$('.sections [data-arg=\"4\"]').click()")
    assert evaluate(
        w,
        """page === 4 && rail.classList.contains('expanded')
        && $('.sections [aria-current]').dataset.arg === '4'
        && document.activeElement === $('main h1')""",
    )
    assert settled_edge() == expanded
    assert evaluate(w, "$('.intro').getBoundingClientRect().left") > before
    perform(w, leave)
    assert settled_edge() == compact
    assert evaluate(w, "$('.intro').getBoundingClientRect().left") == before
    assert evaluate(
        w,
        """!rail.classList.contains('expanded') && $('.sections [aria-current] svg').clientWidth > 0
        && $('[data-do=toggleRail]').getAttribute('aria-expanded') === 'false'""",
    )
    perform(w, "$('.sections [aria-current]').focus()")
    assert evaluate(
        w,
        "!!rail.querySelector(':focus-visible') && rail.classList.contains('expanded')",
    )
    perform(w, "$('main h1').focus()")
    assert evaluate(w, "!rail.classList.contains('expanded')")
    perform(w, "$('.sections [aria-current]').focus()")
    assert evaluate(w, "document.activeElement === $('.sections [aria-current]')")
    perform(
        w,
        """document.activeElement.dispatchEvent(new KeyboardEvent(
        'keydown', {key:'ArrowDown', bubbles:true}))""",
    )
    assert evaluate(w, "document.activeElement.dataset.arg === '5'")
    perform(w, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))")
    assert evaluate(
        w,
        "!rail.classList.contains('expanded') && document.activeElement === $('[data-do=toggleRail]')",
    )
    perform(w, "$('[data-do=toggleRail]').click()")
    perform(w, enter)
    assert settled_edge() == compact
    assert evaluate(w, "displayPref('sidebar') === 'compact'")
    perform(w, "$('[data-do=toggleRail]').click()")
    perform(w, enter)
    perform(w, "$('.sections [data-arg=\"2\"]').click()")
    assert evaluate(
        w,
        """page === 2 && rail.classList.contains('expanded')
        && $('[data-do=toggleRail]').getAttribute('aria-pressed') === 'false'
        && displayPref('sidebar') === 'auto' && !railPinned
        && $('.sections [aria-current]').dataset.arg === '2'""",
    )
    assert settled_edge() == expanded
    assert evaluate(w, "$('.intro').getBoundingClientRect().left") > before
    perform(w, leave)
    assert settled_edge() == compact
    perform(w, enter)
    assert settled_edge() == expanded
    perform(
        w, "rail.dispatchEvent(new PointerEvent('pointercancel',{pointerType:'mouse'}))"
    )
    assert settled_edge() == compact
    assert evaluate(w, "$('.intro').getBoundingClientRect().left") == before
    for width in (320, 375, 390, 430, 768, 1024, 1149, 1150, 1151, 1152, 1440):
        resize_viewport(w, width, 800)
        assert evaluate(w, "document.documentElement.scrollWidth <= innerWidth + 1")
        if evaluate(w, 'matchMedia("(width > 1150px)").matches'):
            assert evaluate(
                w,
                """$('.sections').clientWidth > 0 && !$('[data-do=sectionMenu]').clientWidth &&
                $('.sections').scrollWidth <= $('.sections').clientWidth + 1 &&
                document.querySelectorAll('.sections button').length === 11""",
            )
            continue
        assert evaluate(
            w,
            "!rail.clientWidth && !!$('[data-do=sectionMenu]').clientWidth",
        )
        assert evaluate(w, "$('.top').getBoundingClientRect().height === 56")
        perform(w, "$('[data-do=sectionMenu]').click()")
        assert evaluate(
            w, "document.querySelectorAll('.sheetNav button').length === 11"
        )
        perform(w, "$('.sheetNav [data-arg=\"4\"]').click()")
        assert evaluate(w, "page === 4 && !modal.open")
        if width <= 430:
            perform(w, "$('[data-do=settings]').click()")
            perform(w, "$('.preferences [data-do=fx]').click()")
            assert evaluate(w, "modal.open && !!$('dialog select')")
            perform(w, "modal.close()")


@pytest.mark.parametrize("minimum", [None, 17])
def test_header_mark_tracks_body_and_keeps_unsaved_label_visible(
    preference_window, minimum
):
    w = preference_window
    if minimum:
        w.browser.settings().setFontSize(
            app.QWebEngineSettings.FontSize.MinimumFontSize, minimum
        )
    perform(w, "setPref('motion','reduced')")
    perform(w, "run('checkpoint',{label:'Synthetic'})")
    perform(w, "navigate(7)")
    for lang in ("ru", "en"):
        perform(w, f"setPref('language','{lang}')")
        for width in (320, 360, 361, 390, 760, 761, 1150, 1151, 1366):
            resize_viewport(w, width, 720)
            for expanded in (False, True) if width > 1150 else (False,):
                perform(w, f"pinRail({json.dumps(expanded)})")
                result = evaluate(
                    w,
                    """(() => {
                        const root = document.documentElement;
                        const top = $("header .top");
                        const mark = $(".productMark").getBoundingClientRect();
                        const title = $("main h1").getBoundingClientRect();
                        const file = top.querySelector(".brand span");
                        if (top.scrollWidth > top.clientWidth + 1 ||
                            root.scrollWidth > root.clientWidth + 1) return "overflow";
                        if ([...top.querySelectorAll("button")].some(
                            b => b.scrollWidth > b.clientWidth + 1)) return "controls";
                        if (!top.querySelector(".brand .unsaved")?.offsetWidth ||
                            file.scrollWidth > file.clientWidth + 1) return "files";
                        if (!!mark.width !== matchMedia("(width > 360px)").matches)
                            return "mark";
                        if (mark.width && Math.abs(mark.left - title.left) > .1)
                            return "alignment";
                        return "ok";
                    })()""",
                )
                assert result == "ok", (lang, width, expanded, result)


def test_rate_rejects_grouping_and_previews_inverse(window, monkeypatch):
    w = window
    ready(w)
    monkeypatch.setattr(w.bridge, "workspace", app.Workspace.pilot())
    perform(w, "ru=false;run('view')")
    perform(
        w,
        "currency();const target=$('[name=target]');target.value='KRW';target.onchange();",
    )
    perform(w, "$('[name=rate]').value='1,400';$('form').requestSubmit()")
    assert "without thousands separators" in evaluate(w, "$('#error').textContent")
    assert w.bridge.workspace.exchange.target == "USD"
    perform(w, "$('[name=rate]').value='1 400';$('form').requestSubmit()")
    assert evaluate(w, "$('[name=rate]').getAttribute('aria-invalid')") == "true"
    perform(w, "$('[name=rate]').value='1400';$('[name=rate]').oninput()")
    assert "1 KRW ≈" in evaluate(w, "$('#inverseRate').textContent")
    perform(w, "$('form').requestSubmit()")
    assert w.bridge.workspace.exchange.rate == 1400


def test_review_task_and_risk_controls(window, monkeypatch):
    w = window
    ready(w)
    with monkeypatch.context() as context:
        context.setattr(w.bridge, "workspace", app.Workspace.pilot())
        context.setattr(w.bridge, "dirty", False)
        perform(w, "ru=false;run('view')")
        perform(
            w,
            "navigate(8);$('[data-do=checkpoint]').click();$('[name=label]').value='Initial';$('form').requestSubmit()",
        )
        perform(
            w,
            "navigate(5);$('[data-do=task]').click();$('[name=Due]').value='2001-01-03';$('[name=Comment]').value='Local reviewer note';$('form').requestSubmit()",
        )
        assert (
            w.bridge.workspace.saved["FIN-business_sales"].Comment
            == "Local reviewer note"
        )
        perform(w, "$('[data-arg=Overdue]').click()")
        assert (
            evaluate(w, "document.querySelectorAll('main [data-do=task]').length") == 1
        )
        perform(w, "$('main [data-do=task]').click()")
        assert evaluate(w, "$('[name=Comment]').value") == "Local reviewer note"
        perform(w, "$('[name=Status]').value='Done';$('form').requestSubmit()")
        assert not evaluate(w, "!!$('main [data-do=task]')")
        perform(
            w,
            "navigate(8);$('[data-do=checkpoint]').click();$('[name=label]').value='Approved';$('form').requestSubmit()",
        )
        # Open the live task again; comparing two earlier checkpoints must still
        # show its prior transition. Keep the active workspace and dirty bit intact.
        perform(
            w,
            "navigate(5);$('main [data-do=task]').click();$('[name=Status]').value='In Progress';$('form').requestSubmit()",
        )
        context.setattr(w.bridge, "dirty", False)
        before = w.bridge.workspace.model_dump_json()
        perform(w, "navigate(8)")
        assert "FIN-business_sales" in evaluate(w, "$('#reviewDifference').innerText")
        perform(
            w,
            "$('[name=CompareFrom]').value='0';$('[name=CompareFrom]').dispatchEvent(new Event('change',{bubbles:true}))",
        )
        perform(
            w,
            "$('[name=CompareTo]').value='1';$('[name=CompareTo]').dispatchEvent(new Event('change',{bubbles:true}))",
        )
        for _ in range(150):
            if evaluate(w, "!!$('#reviewDifference table')"):
                break
            pause()
        assert "FIN-business_sales" in evaluate(w, "$('#reviewDifference').innerText")
        assert not w.bridge.dirty and w.bridge.workspace.model_dump_json() == before
        capture(w, "qa-history")
        perform(w, "navigate(3);$('[data-arg=initial]').click();$('.item').click()")
        perform(
            w,
            "$('[name=Strategy]').value='Mitigate';$('[name=ReviewDate]').value='2027-01-05';$('[name=ResidualProbability]').value='2';$('[name=ResidualImpact]').value='3';$('[name=Exposure]').value='350';$('form').requestSubmit()",
        )
        assert w.bridge.workspace.risks[0].Exposure == 350
        perform(w, "$('[data-arg=residual]').click()")
        assert evaluate(w, "$('.item strong').textContent") == "6"
        assert "Medium" in evaluate(w, "$('.item').innerText")
        assert "2027-01-05" in evaluate(w, "$('.item').innerText")
        capture(w, "qa-residual")
    perform(w, "residual=false;run('view')")


def test_review_history_limit_explains_how_to_continue(window, monkeypatch):
    bridge = window.bridge
    pilot = app.Workspace.pilot()
    full = pilot.model_copy(update={"history": [pilot.checkpoint("Trial")] * 50})
    monkeypatch.setattr(bridge, "workspace", full)
    request = json.dumps({"op": "checkpoint", "ru": False, "data": {"label": "Next"}})
    reply = json.loads(bridge.request(request))
    assert "Remove one" in reply["error"]
    assert bridge.workspace == full


def assert_title_visible(pdf):
    """Render the project title band, excluding all section rules."""
    from PySide6.QtCore import QBuffer, QIODevice, QSize
    from PySide6.QtPdf import QPdfDocument

    buffer = QBuffer()
    buffer.setData(pdf)
    buffer.open(QIODevice.ReadOnly)
    document = QPdfDocument()
    document.load(buffer)
    image = document.render(0, QSize(595, 842))
    assert not image.isNull()
    pixels = (image.pixelColor(x, y) for y in range(45, 93) for x in range(16, 580))
    assert sum(c.alpha() > 128 and c.lightness() < 200 for c in pixels) > 100


def test_report_exports(window, tmp_path, monkeypatch):
    """Drive the report buttons and real atomic writes; only replace the picker."""
    import csv
    from io import BytesIO, StringIO

    from openpyxl import load_workbook
    from openpyxl.worksheet import _writer
    from pypdf import PdfReader

    def reject_scratch(*args, **kwargs):
        pytest.fail("A worksheet must not be staged in a plaintext temporary file")

    monkeypatch.setattr(_writer, "create_temporary_file", reject_scratch)

    folder = tmp_path / "Отчёты за год"
    folder.mkdir()
    address = "assignee@example.invalid"
    sample = app.Workspace.pilot().change(
        "task",
        {
            "id": "FIN-revenue",
            "assignment": {"Priority": "High", "Status": "To Do", "Assignee": address},
        },
    )
    owner = "Synthetic Risk Lead"
    reviewer = "Synthetic Review Team"
    sample = sample.change(
        "risk",
        {
            "previous": sample.risks[0].ID,
            "risk": dict(sample.risks[0].model_dump(), Owner=owner),
        },
    ).change(
        "task",
        {
            "id": "FIN-expenses",
            "assignment": {"Priority": "High", "Status": "To Do", "Assignee": reviewer},
        },
    )
    ready(window)
    monkeypatch.setattr(window.bridge, "workspace", sample)
    perform(window, "ru=true;run('view')")
    perform(window, "navigate(6)")

    def save(kind, name, opt_in=False):
        path = folder / name
        monkeypatch.setattr(
            app.QFileDialog, "getSaveFileName", lambda *args: (str(path), "")
        )
        perform(window, f"""$('.exports [data-arg="{kind}"]').click()""")
        if kind in ("jira", "html", "xlsx"):
            assert evaluate(window, "!$('[name=includeAssignees]').checked")
            if opt_in:
                perform(window, "$('[name=includeAssignees]').click()")
        perform(window, "$('dialog [data-do=export]').click()")
        assert evaluate(window, "!modal.open")
        data = (path if path.suffix else path.with_suffix("." + kind)).read_bytes()
        if not opt_in:
            assert address.encode() not in data
        return data

    book = load_workbook(BytesIO(save("xlsx", "Расчёты")))
    assert book["План"]["A2"].value == 347506.20
    assert book["План"]["A2"].data_type == "n"
    assert "[redacted]" in list(book["Задачи"].values)[3]

    def cells(workbook):
        return {v for sheet in workbook for row in sheet.values for v in row}

    html = save("html", "Обзор.html").decode()
    assert "347 506,20" in html
    assert not {owner, reviewer, address} & cells(book)
    assert owner not in html and reviewer not in html
    shared = load_workbook(BytesIO(save("xlsx", "Расчёты.xlsx", True)))
    assert {owner, reviewer} <= cells(shared) and address not in cells(shared)
    shared_html = save("html", "Обзор.html", True).decode()
    assert (
        owner in shared_html and reviewer in shared_html and address not in shared_html
    )
    # Sensitive opt-in applies once, not to the next report.
    assert reviewer not in save("html", "Обзор.html").decode()
    pdf = save("pdf", "Сводка.pdf")
    brief = PdfReader(BytesIO(pdf))
    assert len(brief.pages) == 1
    text = "".join(brief.pages[0].extract_text().split())
    assert all(token in text for token in ("Сводка", "Workspace", "347506,20", "USD"))
    assert_title_visible(pdf)
    findings = save("csv", "Замечания.CSV").decode("utf-8-sig")
    rows = csv.DictReader(StringIO(findings), delimiter=";")
    budget = next(row for row in rows if row["Код"] == "CTL-over_budget")
    assert budget["Отклонение"] == "7501,24"
    for opt_in in (False, True):
        raw = save("jira", "Задачи.csv", opt_in).decode("utf-8-sig")
        tasks = csv.DictReader(StringIO(raw))
        row = next(r for r in tasks if r["Related Finding"] == "FIN-revenue")
        assert row["Assignee"] == (address if opt_in else "")
    assert len(list(folder.iterdir())) == 5


def test_fontless_pdf_does_not_replace_file(window, tmp_path, monkeypatch):
    from project_auditor import briefing

    path = tmp_path / "previous.pdf"
    path.write_bytes(b"existing file")
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(path), "")
    )
    monkeypatch.setattr(briefing.QFontDatabase, "families", lambda *args: [])
    monkeypatch.setattr(briefing.QStandardPaths, "standardLocations", lambda *args: [])
    response = window.bridge.request('{"op":"write","ru":true,"data":{"kind":"pdf"}}')
    assert "шрифты" in json.loads(response)["error"]
    assert path.read_bytes() == b"existing file"


def test_save_error_keeps_session_private(window, tmp_path, monkeypatch):
    bridge = window.bridge
    original = bridge.workspace
    monkeypatch.setattr(bridge, "dirty", True)
    path = tmp_path / "missing-private-folder" / "report.xlsx"
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(path), "")
    )
    reply = json.loads(
        bridge.request('{"op":"write","ru":false,"data":{"kind":"xlsx"}}')
    )
    assert "writable folder" in reply["error"]
    assert path.parent.name not in reply["error"]
    assert not path.exists() and bridge.workspace is original and bridge.dirty


def test_corporate_project_menu(window, tmp_path, monkeypatch):
    w = window
    ready(w)
    bridge = w.bridge
    path = tmp_path / "review.audit"
    monkeypatch.setattr(bridge, "confirm", lambda: True)
    monkeypatch.setattr(bridge, "password", lambda *args: "temporary test password")
    monkeypatch.setattr(bridge, "restricted", False)
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(path), "")
    )
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(path), "")
    )
    menu = "$('[data-do=files]').click();$('dialog [data-do=corporate]').click();"
    perform(w, "ru=false;run('demo')")
    perform(w, menu + "$('[data-do=training][data-arg=manufacturing]').click()")
    assert evaluate(w, "state.demo && state.project.name==='Batch 100'")
    perform(
        w,
        menu
        + "$('[data-do=reviewRules]').click();$('[data-arg=subscriptions]').click()",
    )
    perform(w, "$('[name=title]').value='Review 1';$('form').requestSubmit()")
    assert bridge.workspace.procedure.title == "Review 1"
    assert bridge.workspace.project.variance_limit == 15
    perform(
        w, menu + "$('[data-do=backup]').click();$('[data-do=confirmBackup]').click()"
    )
    assert path.is_file() and bridge.dirty
    perform(w, menu + "$('[data-do=startTemplate][data-arg=subscriptions]').click()")
    perform(w, "$('[name=name]').value='Another plan';$('form').requestSubmit()")
    assert evaluate(w, "!state.demo && state.project.name==='Another plan'")
    perform(
        w, menu + "$('[data-do=restore]').click();$('[data-do=confirmRestore]').click()"
    )
    assert bridge.workspace.project.name == "Batch 100" and bridge.dirty
    assert bridge.workspace.procedure.title == "Review 1"
    perform(
        w,
        menu
        + "$('[data-do=restrictSession]').click();$('[data-do=confirmRestriction]').click()",
    )
    assert bridge.restricted and evaluate(w, "state.restricted")
    perform(w, "ru=true;run('demo')")
    perform(w, menu + "$('[data-do=backup]').click()")
    assert evaluate(w, "modal.textContent.includes('Без текста')")
    assert evaluate(w, "!modal.querySelector('[name=includeDocument]')")
    perform(w, "modal.close()")


def test_filter_focus_clears_active_underline(preference_window):
    w = preference_window
    resize_viewport(w, 1360, 768)
    for script in (
        "navigate(1); $('.register [data-arg=Confirmed]').click()",
        "navigate(2); $('main .segment button:nth-child(2)').click()",
        "navigate(3); $('main [data-do=basis][data-arg=residual]').click()",
        "navigate(5); $('main .segment button:nth-child(2)').click()",
        "navigate(0); $('#chart nav button').focus(); $('#chart nav button').click()",
        "$('main [data-do=project]').click(); $('dialog [data-do=tab]').focus()",
    ):
        perform(w, script)
        assert evaluate(
            w,
            """(() => {
                const b = document.activeElement;
                if (!b.matches(':focus-visible:is(.active, [aria-pressed=true])')) return false;
                const ring = getComputedStyle(b, '::before'), line = getComputedStyle(b, '::after');
                // WebEngine snaps borders down to whole device pixels at fractional DPI.
                const pixels = Math.round(parseFloat(ring.borderBottomWidth) * devicePixelRatio);
                return ring.content !== "none" && pixels === Math.max(1, Math.floor(2 * devicePixelRatio)) &&
                    ring.borderRadius === "7px" && line.height === "2px" &&
                    ring.borderColor === line.backgroundColor &&
                    parseFloat(ring.bottom) - parseFloat(line.bottom) - parseFloat(line.height) >= 2;
            })()""",
        ), script


def test_register_rows_stay_in_place(preference_window):
    w = preference_window
    resize_viewport(w, 1360, 768)
    assert evaluate(
        w,
        """(() => {
            Object.defineProperty(reducedMotion, "matches", {value:false, configurable:true});
            try {
                const stationary = () => {
                    const rows = [...document.querySelectorAll(".register .ledgerRow, main .item")];
                    return rows.length && !rows.slice(0, 4).some(row => row.getAnimations().some(a =>
                        a.effect.getKeyframes().some(k => k.transform || k.translate || k.scale)));
                };
                navigate(0);
                navigate(1);
                if (!stationary()) return false;
                for (const index of [1, 2, 0]) {
                    document.querySelectorAll(".register .segment button")[index].click();
                    if (!stationary()) return false;
                }
                navigate(5);
                if (!stationary()) return false;
                $('main [data-arg=Open]').click();
                if (!stationary()) return false;
                navigate(3);
                if (!stationary()) return false;
                const cell = $('.grid button:not([disabled])');
                const id = cell.dataset.arg;
                cell.focus();
                cell.click();
                if (!stationary() || !document.activeElement.matches('.grid [aria-pressed=true]') ||
                    document.activeElement.dataset.arg !== id) return false;
                $('.riskItems [data-do=cell]').click();
                return stationary() && document.activeElement.matches('.grid [aria-pressed=false]') &&
                    document.activeElement.dataset.arg === id;
            } finally {
                delete reducedMotion.matches;
                reducedMotion.dispatchEvent(new Event("change"));
            }
        })()""",
    )


def test_risk_selects_keep_focus(preference_window):
    w = preference_window
    perform(w, "navigate(3)")
    resize_viewport(w, 320, 500)
    assert evaluate(
        w,
        """(() => {
            const cell = $('.grid button:not([disabled])');
            cell.focus();
            cell.click();
            const reset = $('.riskItems [data-do=cell]');
            reset.focus();
            reset.click();
            const active = document.activeElement;
            const r = active.getBoundingClientRect();
            return active.dataset.arg === cell.dataset.arg && active.matches(':focus-visible') &&
                r.top >= $("header").getBoundingClientRect().bottom && r.bottom <= innerHeight;
        })()""",
    )
    assert evaluate(
        w,
        """["category", "status"].every(name => {
            const field = $("main select[name=" + name + "]");
            field.focus();
            field.selectedIndex = 1;
            field.dispatchEvent(new Event("change", {bubbles:true}));
            return document.activeElement.name === name && document.activeElement.selectedIndex === 1;
        })""",
    )


def test_connected_filter_markers_and_flow_ranges(preference_window):
    w = preference_window
    resize_viewport(w, 1360, 900)
    assert evaluate(
        w,
        """(() => {
            const effects = () => document.getAnimations().filter(a => a.id);
            const marker = id => effects().find(a => a.id === id);
            Object.defineProperty(reducedMotion, "matches", {value:false, configurable:true});
            try {
                navigate(0);
                const modes = document.querySelectorAll("#chart nav button");
                for (const i of [2, 1, 0, 2]) {
                    modes[i].click();
                    if (marker("chart-tab")?.effect.target !== modes[i] || effects().length > 12)
                        return false;
                }
                if (document.querySelectorAll(".columns .bar").length !== state.months.length ||
                    document.querySelectorAll(".columns > g").length > 8) return false;
                for (const page of [1, 2, 5]) {
                    navigate(page);
                    document.querySelectorAll("main .segment button")[1].click();
                    const current = $("main .segment .active");
                    if (marker("filter-tab")?.effect.target !== current ||
                        document.activeElement !== current || effects().length > 12) return false;
                    if (page === 1) {
                        // The same finding stays selected. Neither its controls nor the
                        // leading edge of the underline should bounce back into place.
                        if (marker("evidence")) return false;
                        const bar = marker("filter-tab");
                        bar.pause();
                        const box = current.getBoundingClientRect();
                        let previous = -Infinity;
                        for (const part of [0, .36, .78, .96]) {
                            bar.currentTime = part * bar.effect.getTiming().duration;
                            const style = getComputedStyle(current, "::after");
                            const m = new DOMMatrixReadOnly(style.transform);
                            const left = m.m41 + box.width * (1 - m.m11) / 2;
                            if (left > .1 || left < previous - .1) return false;
                            previous = left;
                        }
                    }
                }
                return true;
            } finally {
                delete reducedMotion.matches;
                reducedMotion.dispatchEvent(new Event("change"));
            }
        })()""",
    )
    perform(w, "setPref('motion', 'reduced')")
    assert evaluate(
        w,
        """navigate(0); document.querySelectorAll("#chart nav button")[2].click();
        document.querySelectorAll(".bar").length === state.months.length &&
        !document.getAnimations().some(a => a.id)""",
    )


def test_financial_grid_and_repeated_filters_stay_in_place(preference_window):
    w = preference_window
    resize_viewport(w, 1366, 768)
    perform(w, "run('checkpoint',{label:'Synthetic'})")
    assert evaluate(
        w,
        """(() => {
            const effects = () => document.getAnimations().filter(a => a.id);
            const stable = id => effects().some(a => a.id === id) &&
                effects().filter(a => a.effect.target.matches("td")).every(a =>
                    a.effect.getKeyframes().every(k => !k.transform && !k.translate));
            Object.defineProperty(reducedMotion, "matches", {value:false, configurable:true});
            try {
                navigate(9);
                if (!stable("business") || !stable("consumer")) return false;
                navigate(8);
                if (!stable("revision")) return false;
                motion.comparison($("#reviewDifference"), "CompareFrom");
                if (!stable("difference")) return false;
                for (const section of [1, 2, 5]) {
                    navigate(section);
                    document.querySelectorAll("main .segment button")[1].click();
                    const current = $("main .segment .active");
                    const bar = effects().find(a => a.id === "filter-tab");
                    if (!bar || (section === 2 && !stable("scenario"))) return false;
                    bar.pause();
                    bar.currentTime = 85;
                    current.click();
                    if (document.activeElement !== current || !effects().includes(bar) ||
                        bar.currentTime !== 85) return false;
                }
                return true;
            } finally {
                delete reducedMotion.matches;
                reducedMotion.dispatchEvent(new Event("change"));
            }
        })()""",
    )


def test_chapter_switch_resets_nonzero_scroll_without_redundant_scroll(
    preference_window,
):
    w = preference_window
    resize_viewport(w, 1360, 660)
    assert evaluate(
        w,
        """(() => {
            navigate(7);
            const scroll = window.scrollTo;
            const clicks = [];
            window.scrollTo = (...args) => { clicks.push(args); scroll(...args); };
            try {
                $('#rail [data-arg="0"]').click();
                if (scrollY || clicks.length || document.activeElement !== $('main h1')) return false;
                scroll(0, document.documentElement.scrollHeight);
                if (scrollY <= 0) return false;
                $('#rail [data-arg="2"]').click();
                return page === 2 && scrollY === 0 && clicks.length === 1 &&
                    document.activeElement === $('main h1');
            } finally {
                window.scrollTo = scroll;
            }
        })()""",
    )


def test_reselecting_a_chapter_does_not_replace_the_visible_workspace(
    preference_window,
):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    w = preference_window
    resize_viewport(w, 1366, 768)
    perform(w, "setPref('sidebar','compact'); navigate(2)")
    x, y = json.loads(
        evaluate(
            w,
            """(() => {
            $('main [data-do=case][data-arg=Optimistic]').click();
            const r = $('#rail [data-arg="2"]').getBoundingClientRect();
            const summary = $('.scenarioSheet + .table');
            summary.querySelector('.sort').click();
            window.keptChapter = [$('main h1'), $('#chart svg'), summary.querySelector('[aria-sort]')];
            window.scrollTo(0, 100);
            return JSON.stringify([Math.round(r.x+r.width/2), Math.round(r.y+r.height/2)]);
        })()""",
        )
    )
    QTest.mouseClick(
        w.focusProxy() or w,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(x, y),
    )
    pause(100)
    assert evaluate(
        w,
        """chosen === 'Optimistic' && window.scrollY === 0 &&
            keptChapter[0] === $('main h1') && document.activeElement === keptChapter[0] &&
            keptChapter[1] === $('#chart svg') &&
            keptChapter[2] === $('.scenarioSheet + .table [aria-sort]')""",
    )
    assert evaluate(
        w,
        """(() => {
            Object.defineProperty(reducedMotion, "matches", {value:false, configurable:true});
            try {
                navigate(9);
                navigate(2);
                const title = document.getAnimations().find(a => a.id === "chapter-title");
                if (!title) return false;
                title.pause();
                title.currentTime = 85;
                const start = $('.identity').getBoundingClientRect();
                $('#rail [data-arg="2"]').click();
                const end = $('.identity').getBoundingClientRect();
                return title.playState === "paused" && title.currentTime === 85 &&
                    start.x === end.x && start.y === end.y;
            } finally {
                delete reducedMotion.matches;
                reducedMotion.dispatchEvent(new Event("change"));
            }
        })()""",
    )
    # A same-chapter entry with a real scope change still needs to render.
    perform(w, """navigate(1, 'Confirmed'); $('#rail [data-arg="1"]').click()""")
    assert evaluate(
        w, "page === 1 && filter === 'All' && document.activeElement === $('main h1')"
    )


def test_scenario_changes_keep_the_shared_plot_and_table(preference_window):
    w = preference_window
    resize_viewport(w, 1366, 768)
    assert evaluate(
        w,
        """(() => {
            navigate(2);
            const svg = $("#chart svg");
            const summary = $(".scenarioSheet + .table");
            const monthly = $("main details");
            monthly.open = true;
            const key = summary.querySelector(".sort");
            key.click();
            monthly.querySelector(".sort").click();
            const cases = document.querySelectorAll("main [data-do=case]");
            for (const i of [1, 2, 1, 0]) {
                cases[i].click();
                const model = state.models[cases[i].dataset.arg];
                const rows = monthly.querySelector('tbody').rows;
                if (!svg.isConnected || !key.isConnected || !summary.querySelector("[aria-sort]") ||
                    !monthly.open || monthly.querySelector("[aria-sort]") ||
                    rows.length !== model.months.length ||
                    model.months.some((month, r) => Object.entries(month).some(([k, v], c) =>
                        rows[r].cells[c].textContent !== String(tableCell(k, v)))) ||
                    document.activeElement !== cases[i] || !cases[i].matches('[aria-pressed=true]') ||
                    !$(".scenarioSheet > section:last-child h2").textContent.includes(t(chosen)) ||
                    !$("main [data-do=scenario]").textContent.includes(t(chosen))) return false;
            }
            return true;
        })()""",
    )


def test_scenario_titles_stay_put_and_closed_months_wait_for_the_last_choice(
    preference_window,
):
    w = preference_window
    perform(w, "navigate(2)")
    for language in ("ru", "en"):
        if evaluate(w, "document.documentElement.lang") != language:
            perform(w, "$('[data-do=language]').click()")
        for width in (1366, 690, 390):
            resize_viewport(w, width, 820)
            assert evaluate(
                w,
                """(() => {
                    const tabs = document.querySelectorAll("main [data-do=case]");
                    const line = $("#chart .trend");
                    const row = $("main details tbody tr");
                    const anchors = ["[data-do=scenario]", "#chart", ".tornado", ".scenarioSheet + .table"];
                    const positions = () => anchors.map(s => $(s).getBoundingClientRect().top).join();
                    const start = positions();
                    return [0, 1, 2, 0, 1].every(i => {
                        tabs[i].click();
                        return start === positions() && line.isConnected && row.isConnected &&
                            $(".legend .currentCase").textContent === t(chosen) &&
                            $(".scenarioSheet + .table th.currentCase").cellIndex === i + 1 &&
                            $("#chart .currentCase.trend") === document.querySelectorAll(".trend")[i] &&
                            [...document.querySelectorAll("[data-case-label]:not([aria-hidden])")]
                                .every(label => label.dataset.caseLabel === chosen);
                    });
                })()""",
            ), (language, width)
    assert evaluate(
        w,
        """(() => {
            $("main details summary").click();
            const rows = $("main details tbody").rows;
            return chosen === "Optimistic" && state.models[chosen].months.every((month, r) =>
                Object.entries(month).every(([k, v], c) =>
                    rows[r].cells[c].textContent === String(tableCell(k, v))));
        })()""",
    )


def test_motion_interruptions(window):
    """Check native Web Animations synchronously, without timing the renderer."""
    w = window
    ready(w)
    w.resize(1440, 900)
    perform(w, "modal.close(); run('demo')")
    until = time.monotonic() + 5
    while time.monotonic() < until and evaluate(w, "innerWidth") != 1440:
        pause(35)
    assert (
        evaluate(
            w,
            """(() => {
          const active = () => document.getAnimations().filter(a => a.id);
          const is = id => active().some(a => a.id === id);
          const reduce = value => {
            Object.defineProperty(reducedMotion, "matches", {configurable:true, value});
            reducedMotion.dispatchEvent(new Event("change"));
          };
          try {
            reduce(false);
            navigate(0);
            const buttons = document.querySelectorAll("#chart nav button");
            for (let i = 0; i < 24; i++) {
              const mode = (i + 1) % 3;
              buttons[mode].click();
              const paths = document.querySelectorAll("svg animate");
              if (paths.length !== [3, 1, 0][mode] || active().length + paths.length > 12)
                return "geometry";
              if (!is("series") ||
                  buttons[mode].getAttribute("aria-pressed") !== "true") return "chart";
            }
            reduce(true);
            if ($("svg animate") || active().length) return "point cancellation";
            reduce(false);
            $('.sections [data-arg="1"]').click();
            if (!is("chapter-title") || !is("chapter") || document.activeElement !== $("main h1"))
              return "navigation";
            const rows = document.querySelectorAll(".ledgerRow");
            rows[0].focus();
            rows[0].dispatchEvent(new KeyboardEvent(
              "keydown", {key:"ArrowDown", bubbles:true}));
            const panel = $(".inspector");
            const fade = active().find(a => a.id === "evidence");
            if (!fade || document.activeElement !== rows[1] ||
                $(".inspector .evidenceMeta small").textContent !== rows[1].title ||
                getComputedStyle(panel, "::before").content !== "none" ||
                fade.effect.getKeyframes().some(k => k.transform || k.translate || k.scale))
              return "inspector";
            // Scrub among records faster than the fade. Neither the row edge
            // nor the figures should travel, and the fade must not restart.
            fade.pause();
            fade.currentTime = 60;
            for (const i of [2, 1, 0, 1]) {
              const key = document.activeElement === rows[i-1] ? "ArrowDown" : "ArrowUp";
              document.activeElement.dispatchEvent(new KeyboardEvent("keydown", {key, bubbles:true}));
              const edge = getComputedStyle(rows[i], "::before");
              const effects = active().filter(a => $(".auditBench").contains(a.effect.target)
                && a.id !== "register");
              if (effects.length !== 1 || effects[0] !== fade || fade.currentTime !== 60 ||
                  fade.effect.target !== $(".inspector .evidence") ||
                  edge.content === "none" || edge.transform !== "none" ||
                  $(".ledgerRow[aria-current]") !== rows[i] || document.activeElement !== rows[i] ||
                  $(".inspector .evidenceMeta small").textContent !== rows[i].title)
                return "record transition";
            }
            const pending = active();
            reduce(true);
            if (pending.some(a => a.playState !== "idle")) return "in-flight";
            $(".inspector [data-do=finding]").click();
            if (!modal.open || active().length || document.activeElement !== $("dialog h2"))
              return "drawer";
            modal.close();
            navigate(0);
            document.querySelectorAll("#chart nav button")[2].click();
            if (active().length || document.querySelectorAll(".bar").length !== 12)
              return "reduced";
            reduce(false);
            document.querySelectorAll("#chart nav button")[1].click();
            return is("series") ? "ok" : "restart";
          } finally {
            delete reducedMotion.matches;
            if (reducedMotion.matches) reducedMotion.dispatchEvent(new Event("change"));
          }
        })()""",
        )
        == "ok"
    )
    until = time.monotonic() + 5
    settled = "!$('svg animate') && !document.getAnimations().some(a => a.id)"
    while time.monotonic() < until and not evaluate(w, settled):
        pause(40)
    assert evaluate(w, settled)


def test_motion_across_workspace(window):
    """Test distinct, interruptible sequences without measuring elapsed UI time."""
    w = window
    ready(w)
    resize_viewport(w, 1440, 900)
    perform(w, "modal.close(); run('demo')")
    evaluate(
        w,
        """Object.defineProperty(reducedMotion, "matches", {configurable:true, value:false});
        navigate(9);""",
    )
    try:
        sections = [
            "reconciliation",
            "evidence",
            "trace",
            "matrix",
            "document",
            "progress",
            "format",
            "contribution",
            "checkpoint",
            "consumer",
            "preferences",
        ]
        for page, expected in enumerate(sections):
            result = evaluate(
                w,
                f"""(() => {{
                    navigate({page});
                    const active = document.getAnimations().filter(a => a.id);
                    return active.length <= 12 && active.some(a => a.id === "{expected}")
                        && document.documentElement.scrollWidth <= innerWidth + 1;
                }})()""",
            )
            assert result, expected
        assert evaluate(
            w,
            """(() => {
                const has = id => document.getAnimations().some(a => a.id === id);
                navigate(3);
                $('.grid button:not([disabled])').click();
                if (!has("matrix") || !$('.grid [aria-pressed=true]')) return false;
                navigate(2);
                document.querySelectorAll('main [data-do=case]')[1].click();
                if (!has("scenario") || !has("scenario-key") || has("trace") ||
                    document.getAnimations().some(a => a.effect.target.matches("td, .trend")))
                    return false;
                navigate(5);
                $('main [data-arg=Open]').click();
                if (!has("status") || document.activeElement !== $("main .segment .active"))
                    return false;
                $('main [data-do=task]').click();
                queueMicrotask(() => {window.hasSheet = has("surface") && has("surface-title")});
                return modal.open;
            })()""",
        )
        assert evaluate(w, "window.hasSheet")
        assert evaluate(
            w,
            """(() => {
                Object.defineProperty(reducedMotion, "matches", {configurable:true, value:true});
                reducedMotion.dispatchEvent(new Event("change"));
                modal.close();
                navigate(6);
                $('.exports button').click();
                return modal.open && !document.getAnimations().some(a => a.id);
            })()""",
        )
        assert evaluate(w, "!document.getAnimations().some(a => a.id)")
    finally:
        evaluate(
            w,
            """modal.close(); delete window.hasSheet; delete reducedMotion.matches;
            reducedMotion.dispatchEvent(new Event("change"));""",
        )


def test_motion_keeps_context_and_discards_stale_pointer(window):
    """Sampled inputs must never override a later keyboard action or screen."""
    w = window
    ready(w)
    resize_viewport(w, 1360, 932)
    perform(w, "modal.close(); run('demo')")
    try:
        assert evaluate(
            w,
            """(() => {
                Object.defineProperty(reducedMotion, "matches", {value:false, configurable:true});
                const plot = $("figure"), tip = plot.querySelector("output");
                const box = plot.getBoundingClientRect();
                const mode = document.querySelectorAll("#chart nav button")[1];
                mode.click();
                const theme = $('header [data-do=theme]');
                theme.focus();
                theme.click();
                if (document.activeElement !== theme || plot !== $("figure") ||
                    mode.getAttribute("aria-pressed") !== "true") return false;
                theme.click();
                const watch = new MutationObserver(() => {});
                watch.observe(tip, {childList:true});
                for (let i=0; i<128; ++i)
                    plot.dispatchEvent(new PointerEvent("pointermove", {
                        clientX:box.left + box.width * i / 128, pointerType:"mouse"
                    }));
                const batched = !watch.takeRecords().length;
                watch.disconnect();
                plot.focus();
                plot.dispatchEvent(new KeyboardEvent("keydown", {key:"ArrowRight"}));
                return batched && !tip.hidden && tip.textContent.includes(money(state.months[1].Cash));
            })()""",
        )
        pause(100)
        assert evaluate(
            w, "$('figure output').textContent.includes(money(state.months[1].Cash))"
        )
        assert evaluate(
            w,
            """(() => {
                const has = (id) => document.getAnimations().some(a=>a.id===id);
                expandChart();
                if (!has("plot-window")) return false;
                expandChart();
                if (!has("plot-return") || has("plot-window")) return false;
                navigate(1);
                const row = document.querySelectorAll(".ledgerRow")[3];
                row.click();
                const values = $(".inspector .evidenceValues");
                row.click();
                $("header [data-do=theme]").click();
                $("header [data-do=theme]").click();
                if (!values.isConnected || $(".ledgerRow[aria-current]") !== row)
                    return false;
                $(".inspector [data-do=finding]").click();
                queueMicrotask(() => {
                    const shells = modal.getAnimations().filter(a => !a.effect.pseudoElement);
                    const lean = document.documentElement.hasAttribute("data-lean");
                    const target = lean ? modal.querySelector(".close") : modal;
                    window.singleEntry = shells.length === (lean ? 0 : 1) &&
                        target.getAnimations().filter(a => a.id === "surface").length === 1;
                });
                return true;
            })()""",
        )
        assert evaluate(w, "window.singleEntry")
        assert evaluate(
            w,
            """(() => {
                const surface = () => modal.getAnimations().find(a => a.id === "surface");
                const opening = surface();
                const next = modal.querySelectorAll(".evidencePager button")[1];
                next.click();
                queueMicrotask(() => {
                    window.stableShell = modal.open && surface() === opening
                        && (!opening || !modal.getAnimations({subtree:true}).some(a => a.id === "evidence"))
                        && document.activeElement === $("dialog h2") &&
                        $("dialog .evidenceMeta small").textContent === $(".ledgerRow[aria-current]").title;
                });
                return true;
            })()""",
        )
        assert evaluate(w, "window.stableShell")
    finally:
        evaluate(
            w,
            """modal.close(); delete window.singleEntry; delete window.stableShell;
            delete reducedMotion.matches; reducedMotion.dispatchEvent(new Event('change'));
            navigate(0);""",
        )


@pytest.fixture
def preference_window(tmp_path, monkeypatch):
    qt = app.QApplication.instance() or app.QApplication([])
    store = app.QSettings(str(tmp_path / "prefs.ini"), app.QSettings.Format.IniFormat)
    monkeypatch.setattr(app, "QSettings", lambda *_: store)
    monkeypatch.delenv("PROJECT_AUDITOR_RESTRICTED", raising=False)
    w = app.Window()
    w.show()
    ready(w)
    yield w
    w.bridge.dirty = False
    w.close()
    qt.processEvents()


def test_drawer_focus_stays_between_sticky_bars(preference_window):
    w = preference_window
    perform(w, "prefs.motion='reduced';updateMotionPreference();navigate(3)")
    for width, height in ((320, 500), (390, 650), (562, 720), (1366, 768)):
        resize_viewport(w, width, height)
        perform(w, "$('main .item').click()")
        assert evaluate(
            w,
            """(() => {
                const form = modal.querySelector('form');
                const sheet = modal.getBoundingClientRect();
                if (sheet.left < -1 || sheet.right > innerWidth + 1) return false;
                if (innerWidth <= 560 && (
                    Math.abs(form.getBoundingClientRect().left - 16) > 1 ||
                    Math.abs(sheet.right - innerWidth) > 1 ||
                    getComputedStyle(document.documentElement).overflowY !== 'hidden'
                )) return false;
                const fields = [...form.querySelectorAll('input, select')].filter(e => e.offsetWidth);
                return fields.length > 10 && fields.concat([...fields].reverse()).every(field => {
                    field.focus();
                    const r = field.getBoundingClientRect();
                    return document.activeElement === field &&
                        r.top >= form.firstElementChild.getBoundingClientRect().bottom - 1 &&
                        r.bottom <= form.lastElementChild.getBoundingClientRect().top + 1;
                });
            })()""",
        )
        perform(w, "modal.close()")


def test_review_steps_wrap_and_preserve_lines(preference_window):
    w = preference_window
    resize_viewport(w, 320, 570)
    menu = """$('[data-do=files]').click(); $('dialog [data-do=corporate]').click();
              $('dialog [data-do=reviewRules]').click()"""
    perform(w, "prefs.motion='reduced';updateMotionPreference();" + menu)
    assert evaluate(
        w,
        """(() => {
            const steps = [...modal.querySelectorAll('textarea')];
            return steps.length === 3 && modal.scrollWidth <= modal.clientWidth + 1 &&
                steps.every(el => el.required && el.maxLength === 500 &&
                    el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1);
        })()""",
    )
    text = "Сверить расходы и договоры.\nПроверить суммы A & B."
    perform(w, f"$('[name=check]').value={json.dumps(text)}; $('form').requestSubmit()")
    assert w.bridge.workspace.procedure.check == text
    perform(w, menu)
    assert evaluate(w, "$('[name=check]').value") == text
    perform(w, "modal.close()")


def test_app_preferences_from_sidebar_and_native_store(preference_window):
    w = preference_window
    dirty = w.bridge.dirty
    project = w.bridge.workspace
    qt_store = w.bridge.prefs.store
    perform(w, "if(modal.open) modal.close(); navigate(10);")
    assert evaluate(w, "$('.sections [aria-current]').dataset.arg === '10'")
    assert evaluate(
        w, "document.querySelectorAll('.preferences .prefRow').length === 7"
    )
    for key, value in (
        ("motion", "reduced"),
        ("theme", "light"),
        ("sidebar", "compact"),
        ("restricted_start", "on"),
        ("language", "en"),
    ):
        perform(
            w,
            f"""(() => {{
            const el = $('[data-pref={key}]'); el.value = '{value}';
            el.dispatchEvent(new Event('change', {{bubbles:true}}));
        }})()""",
        )
        for _ in range(50):
            if not evaluate(w, "savingPref || busy"):
                break
            pause()
        assert w.bridge.prefs.read()[key] == value
    assert evaluate(
        w,
        "reducedMotion.matches && document.documentElement.hasAttribute('data-less-motion')",
    )
    assert evaluate(w, "document.documentElement.dataset.theme === 'light' && !dark")
    assert evaluate(w, "$('main h1').textContent === 'Settings'")
    assert not w.bridge.restricted
    assert w.bridge.dirty is dirty and w.bridge.workspace is project
    assert "error" in json.loads(
        w.bridge.preferences("project", "unlisted-demo-sentinel")
    )
    assert not any("project" in key for key in qt_store.allKeys())
    fresh = app.Window()
    try:
        fresh.show()
        ready(fresh)
        assert fresh.bridge.restricted
        assert evaluate(
            fresh,
            """document.documentElement.lang === 'en'
          && document.documentElement.dataset.theme === 'light'
          && reducedMotion.matches && prefs.sidebar === 'compact'""",
        )
        assert "error" not in json.loads(
            fresh.bridge.preferences("restricted_start", "off")
        )
        assert fresh.bridge.restricted
        assert "error" in json.loads(fresh.bridge.preferences("theme", "blue"))
    finally:
        fresh.close()
        for key in qt_store.allKeys():
            qt_store.remove(key)
        qt_store.sync()


def test_preferences_and_audit_months_share_a_consistent_control_grid(
    preference_window,
):
    w = preference_window
    perform(w, "prefs = {...prefs, motion: 'reduced'}; updateMotionPreference();")
    for width, height in (
        (1440, 960),
        (1366, 768),
        (1280, 720),
        (900, 960),
        (561, 640),
        (520, 960),
        (390, 650),
        (320, 500),
    ):
        resize_viewport(w, width, height)
        for ru in (True, False):
            perform(w, f"ru={str(ru).lower()}; page=10; dark=ru; render();")
            assert evaluate(
                w,
                """(() => {
                    const rows = [...document.querySelectorAll('.prefRow')];
                    const box = (el) => el.getBoundingClientRect();
                    const controls = rows.map(row => box(row.lastElementChild));
                    const close = (a, b) => Math.abs(a - b) < 1;
                    const sections = [...document.querySelectorAll('.prefSection')];
                    const title = box($('.intro'));
                    return rows.length === 7 && sections.length === 3 &&
                        document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1 &&
                        sections.every((section, i) =>
                            close(box(section).left, title.left) &&
                            close(box(section).right, title.right) &&
                            (!i || box(section).top > box(sections[i - 1]).bottom)) &&
                        rows.every((row, i) => {
                            const field = row.lastElementChild;
                            const bounds = box(row);
                            const control = controls[i];
                            const caption = box(row.firstElementChild);
                            return getComputedStyle(row).marginBlock === '0px' &&
                                control.height >= 40 &&
                                close(control.left, controls[0].left) &&
                                close(control.right, bounds.right) &&
                                (innerWidth > 560
                                    ? caption.right < control.left &&
                                      close(caption.top + caption.height / 2,
                                            control.top + control.height / 2)
                                    : caption.bottom < control.top) &&
                                field.clientWidth > 0 &&
                                (field.tagName !== 'SELECT' || matchMedia('(forced-colors: active)').matches ||
                                    (getComputedStyle(field).appearance === 'none' &&
                                     getComputedStyle(field).backgroundSize === '5px 5px, 5px 5px' &&
                                     getComputedStyle(field).paddingInlineEnd === '34px'));
                        }) &&
                        sections.every(section => {
                            const group = [...section.querySelectorAll('.prefRow')];
                            return group.slice(1).every((row, i) =>
                                close(box(row).top, box(group[i]).bottom));
                        });
                })()""",
            ), (width, ru)
            perform(w, "navigate(7)")
            assert evaluate(
                w,
                """(() => {
                    const entry = $('[name=period]');
                    const chart = $('[name=bridgeMonth]');
                    const action = $('.actualEntry [data-do=actual]');
                    const labels = document.documentElement.lang === 'ru'
                        ? ['Месяц ввода', 'Месяц на графике']
                        : ['Entry month', 'Chart month'];
                    return [entry, chart].every((field, i) =>
                        field.getAttribute('aria-label') === labels[i] &&
                        field.labels[0].textContent.startsWith(labels[i]) &&
                        field.selectedOptions[0].textContent ===
                            field.value.padStart(2, '0') &&
                        field.getBoundingClientRect().height >= 40) &&
                        Math.abs(entry.getBoundingClientRect().bottom -
                                 action.getBoundingClientRect().bottom) < 1 &&
                        Math.abs(action.getBoundingClientRect().left -
                                 entry.getBoundingClientRect().right -
                                 parseFloat(getComputedStyle(action.parentElement).columnGap)) < 1 &&
                        entry.value !== chart.value;
                })()""",
            ), (width, ru)


def test_month_choice_is_not_reset_by_redraw(preference_window):
    w = preference_window
    perform(w, "navigate(7)")
    perform(
        w,
        """(() => {
            const field = $('[name=period]');
            field.value = '6';
            field.dispatchEvent(new Event('change', {bubbles:true}));
            render();
        })()""",
    )
    assert evaluate(
        w,
        """$('[name=period]').value === '6' &&
           $('[name=bridgeMonth]').value === '3'""",
    )


def test_settings_transition_does_not_move_control_rows(preference_window):
    w = preference_window
    resize_viewport(w, 1440, 960)
    perform(w, "navigate(0)")
    evaluate(w, "navigate(10); true;")
    assert evaluate(
        w,
        """(() => {
            const rows = [...document.querySelectorAll('.prefRow')];
            return rows.length === 7 &&
                rows.every(row => getComputedStyle(row).transform === 'none' &&
                    getComputedStyle(row.lastElementChild).transform === 'none') &&
                document.getAnimations().every(animation => {
                    const target = animation.effect.target;
                    return !target?.closest('.prefRow') ||
                        target.matches('.prefRow > span');
                });
        })()""",
    )


def test_reduced_motion_also_disables_dialog_backdrop(preference_window):
    w = preference_window
    perform(w, "setPref('motion', 'reduced')")
    try:
        assert evaluate(
            w,
            """(() => {
                $('[data-do=files]').click();
                return modal.open &&
                    getComputedStyle(modal, '::backdrop').animationName === 'none';
            })()""",
        )
    finally:
        perform(w, "modal.close()")


def test_reduced_motion_folds_evidence_without_delay(preference_window):
    w = preference_window
    perform(w, "setPref('motion', 'reduced')")
    perform(w, "navigate(4)")
    assert evaluate(
        w,
        """(() => {
            const item = $('.finding[open]');
            const toggle = item.querySelector('summary');
            const full = item.offsetHeight;
            toggle.click();
            const closed = item.offsetHeight;
            toggle.click();
            return closed < full && item.offsetHeight === full;
        })()""",
    )


def test_review_comparison_keeps_long_selection_labels_readable(preference_window):
    w = preference_window
    resize_viewport(w, 320, 570)
    labels = [
        "Проверка расчётов, связанных с расходами и договорами первой очереди",
        "Approval review and supporting reconciliations, phase two for the pilot",
    ]
    for label in labels:
        perform(
            w,
            "navigate(8);$('[data-do=checkpoint]').click();"
            f"$('[name=label]').value={json.dumps(label)};$('form').requestSubmit()",
        )
    perform(
        w,
        """(() => {
            const from = $('[name=CompareFrom]');
            from.value = '0';
            from.dispatchEvent(new Event('change', {bubbles:true}));
            const to = $('[name=CompareTo]');
            to.value = '1';
            to.dispatchEvent(new Event('change', {bubbles:true}));
        })()""",
    )
    verdict = evaluate(
        w,
        """JSON.stringify([...document.querySelectorAll('.reviewFields small')].map(e =>
            [e.textContent, e.scrollWidth <= e.clientWidth + 1]))""",
    )
    visible = json.loads(verdict)
    assert len(visible) == 2
    for (text, fits), label in zip(visible, labels, strict=True):
        assert label[:60] in text and fits


def test_compact_desktop_does_not_scroll_short_views_or_hide_long_ones(
    preference_window,
):
    w = preference_window
    perform(w, "setPref('motion', 'reduced')")
    for lang in ("ru", "en"):
        perform(w, f"setPref('language', '{lang}')")
        for width, height in ((1440, 900), (1366, 768), (1280, 720)):
            resize_viewport(w, width, height)
            perform(w, "navigate(0)")
            assert evaluate(
                w,
                """document.documentElement.scrollHeight <= innerHeight + 1 &&
                    $('.periods .sectionTitle button').getClientRects().length === 1""",
            ), (width, height, lang, "overview")
            if width == 1280:
                perform(w, "pinRail(true)")
                assert evaluate(
                    w,
                    "$('#rail').classList.contains('expanded') && "
                    "document.documentElement.scrollHeight <= innerHeight + 1",
                ), (width, height, lang, "expanded overview")
                perform(w, "pinRail(false)")
            perform(w, "$('.periods .sectionTitle button').click()")
            assert evaluate(
                w,
                """page === 7 && document.documentElement.scrollHeight > innerHeight + 50 &&
                   !!$('.comparisonHeading') && !!$('.actualEntry select')""",
            )
            perform(w, "navigate(10)")
            assert evaluate(
                w,
                """document.documentElement.scrollHeight <= innerHeight + 1 &&
                    [...document.querySelectorAll('.prefRow :is(select,button)')].length === 7 &&
                    [...document.querySelectorAll('.prefRow :is(select,button)')].every(el =>
                        el.getBoundingClientRect().bottom <= innerHeight)""",
            ), (width, height, lang, "settings")
    resize_viewport(w, 390, 650)
    assert evaluate(
        w,
        "document.documentElement.scrollHeight > innerHeight && !!$('.preferences [data-do=fx]')",
    )
    evaluate(w, "$('.preferences [data-do=fx]').focus(); true;")
    assert evaluate(
        w, "window.scrollY > 0 && document.activeElement.dataset.do === 'fx'"
    )


def test_slow_import_remains_responsive_and_cancels(
    preference_window, monkeypatch, tmp_path
):
    from threading import Event

    w = preference_window
    source = tmp_path / "synthetic-project-not-for-ui.docx"
    source.write_bytes(b"fixture bytes")
    started = Event()
    initial = w.bridge.workspace
    w.bridge.dirty = True

    def slow_parser(ext, data, *, stop):
        assert ext == ".docx" and data == b"fixture bytes"
        started.set()
        if stop.wait(4):
            raise desktop_load.ImportStopped
        raise AssertionError("Cancellation was never delivered")

    monkeypatch.setattr(desktop_load, "read_complex", slow_parser)
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(source), "")
    )
    evaluate(w, "$('[data-do=files]').click(); run('brief')")
    deadline = time.monotonic() + 2.5
    while time.monotonic() < deadline and (
        not started.is_set() or evaluate(w, "$('#operation').hidden")
    ):
        pause(25)
    assert started.is_set() and evaluate(
        w, "!$('#operation').hidden && busy && !modal.open"
    )
    evaluate(w, "navigate(6)")
    assert evaluate(w, "page === 6 && $('main').getAttribute('aria-busy') === 'true'")
    assert "error" in json.loads(w.bridge.request('{"op":"demo"}'))
    assert w.bridge.workspace is initial and w.bridge.dirty
    evaluate(w, "setPref('motion','reduced')")
    assert w.bridge.prefs.read()["motion"] == "system"
    evaluate(w, "document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape'}))")
    ready(w)
    assert w.bridge.workspace is initial and w.bridge.dirty
    assert evaluate(w, "$('#operation').hidden && !$('main').hasAttribute('aria-busy')")
    assert w.bridge.prefs.read()["motion"] == "reduced"


def test_actual_async_docx_import_and_private_failure(
    preference_window, monkeypatch, tmp_path
):
    from docx import Document

    w = preference_window
    source = tmp_path / "synthetic-private-name.docx"
    fake = Document()
    fake.add_paragraph("Executive Summary")
    fake.add_paragraph("Budget: 230,000")
    fake.save(source)
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(source), "")
    )
    before = w.bridge.workspace
    perform(w, "run('brief')")
    assert w.bridge.workspace is not before and w.bridge.dirty
    assert w.bridge.workspace.brief_text == "Executive Summary\nBudget: 230,000"
    assert evaluate(
        w,
        """!JSON.stringify(state).includes("synthetic-private-name") &&
        !JSON.stringify(state).includes("Budget: 230,000")""",
    )
    current = w.bridge.workspace
    source.write_bytes(b"opaque-synthetic-failure")
    perform(w, "run('brief')")
    assert w.bridge.workspace is current and w.bridge.dirty
    assert evaluate(
        w,
        """!$('#toast').hidden &&
      !$('#toast').textContent.includes("opaque-synthetic-failure") &&
      !$('#toast').textContent.includes("synthetic-private-name")""",
    )


@pytest.mark.parametrize("backup", [False, True])
def test_encrypted_io_keeps_window_alive_and_defers_close(
    preference_window, monkeypatch, tmp_path, backup
):
    from threading import Event

    w = preference_window
    original = w.bridge.workspace
    w.bridge.dirty = True
    target = tmp_path / "synthetic.audit"
    entered, finish = Event(), Event()
    secret = "temporary synthetic password"
    actual = app.vault.seal

    def slow_seal(workspace, passwd):
        entered.set()
        assert finish.wait(5)
        return actual(workspace, passwd)

    monkeypatch.setattr(app.vault, "seal", slow_seal)
    monkeypatch.setattr(w.bridge, "password", lambda *args: secret)
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(target), "")
    )
    # Keep the widget available for assertions after the deferred close.
    w.setAttribute(app.Qt.WA_DeleteOnClose, False)
    close_attempts = []
    monkeypatch.setattr(
        w.bridge, "confirm", lambda: close_attempts.append(True) and False
    )
    try:
        evaluate(
            w,
            "run('backup', {includeDocument:true})"
            if backup
            else "run('write', {kind:'audit',includeDocument:true})",
        )
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and (
            not entered.is_set() or evaluate(w, "$('#operation').hidden")
        ):
            pause(15)
        assert entered.is_set() and not target.exists()
        assert evaluate(
            w, "busy && !$('#operation').hidden && $('#operation button').hidden"
        )
        evaluate(w, "navigate(6)")
        assert evaluate(
            w, "page === 6 && $('main').getAttribute('aria-busy') === 'true'"
        )
        assert "error" in json.loads(w.bridge.request('{"op":"demo"}'))
        w.close()
        assert w.isVisible() and not close_attempts and not target.exists()
    finally:
        finish.set()
    ready(w)
    pause()
    assert close_attempts == [True]
    assert w.bridge.workspace is original and w.bridge.dirty is backup
    assert app.vault.unseal(target.read_bytes(), secret) == original
    assert list(tmp_path.iterdir()) == [target]
    assert evaluate(w, "page === 6 && $('#operation').hidden")
    monkeypatch.setattr(w.bridge, "confirm", lambda: True)


@pytest.mark.parametrize("restricted", [False, True])
def test_filtered_save_cannot_replace_open_project(
    preference_window, monkeypatch, tmp_path, restricted
):
    w = preference_window
    password = "temporary synthetic password"
    sample = w.bridge.workspace.change(
        "task",
        {
            "id": "DOC-8",
            "assignment": {
                "Priority": "High",
                "Status": "Done",
                "Comment": "private example",
            },
        },
    )
    path = source = tmp_path / "synthetic-private.audit"
    original = app.vault.seal(sample, password)
    source.write_bytes(original)
    prompts = []

    def prompt(confirm=False):
        prompts.append(confirm)
        return password

    monkeypatch.setattr(w.bridge, "password", prompt)
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(path), "")
    )
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(path), "")
    )
    perform(w, "run('open')")
    assert w.bridge.workspace == sample and not w.bridge.dirty
    if restricted:
        perform(w, "run('lock_session')")
    save = "$('[data-do=save]').click();$('dialog [data-do=write]').click()"
    perform(w, save)
    assert source.read_bytes() == original and prompts == [False]
    assert not w.bridge.dirty and w.bridge.workspace == sample
    assert evaluate(
        w,
        """!$('#toast').hidden &&
      $('#toast').textContent.includes('другим именем') &&
      !document.body.textContent.includes('synthetic-private')""",
    )
    perform(w, "run('checkpoint',{label:'Synthetic'})")
    current = w.bridge.workspace
    assert w.bridge.dirty and len(current.history) == 1
    # A redacted copy under another name is valid; it is not the working file.
    path = tmp_path / "filtered.audit"
    perform(w, save)
    copy = app.vault.unseal(path.read_bytes(), password)
    assert copy.history == current.history and not copy.brief_text and not copy.saved
    assert w.bridge.dirty and source.read_bytes() == original
    path = source
    perform(w, save)
    assert w.bridge.dirty and source.read_bytes() == original
    assert w.bridge.workspace is current and evaluate(w, "dirty")
    if not restricted:
        perform(
            w,
            "$('[data-do=save]').click();$('[name=includeDocument]').click();$('dialog [data-do=write]').click()",
        )
        assert app.vault.unseal(source.read_bytes(), password) == current
        assert not w.bridge.dirty and evaluate(w, "!dirty")


def test_all_files_open_protects_encrypted_source_from_exports(
    preference_window, monkeypatch, tmp_path
):
    w = preference_window
    password = "temporary synthetic password"
    sample = w.bridge.workspace
    path = source = tmp_path / "synthetic-private.json"
    original = app.vault.seal(sample, password)
    source.write_bytes(original)
    monkeypatch.setattr(w.bridge, "password", lambda *args: password)
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(path), "")
    )
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(path), "")
    )
    perform(w, "ru=false;run('open')")
    assert w.bridge.workspace is not sample and w.bridge.workspace == sample
    perform(w, "run('checkpoint',{label:'Synthetic'})")
    perform(w, "run('write',{kind:'json'})")
    assert w.bridge.dirty and source.read_bytes() == original
    assert evaluate(
        w,
        """$('#toast').textContent.includes('export') &&
      !document.body.textContent.includes('synthetic-private')""",
    )
    path = tmp_path / "export.json"
    perform(w, "run('write',{kind:'json'})")
    assert app.Project.model_validate_json(path.read_bytes()) == sample.project
    assert w.bridge.dirty and source.read_bytes() == original


def test_replaced_project_is_also_protected_through_alias(
    preference_window, monkeypatch, tmp_path
):
    w = preference_window
    password = "temporary synthetic password"
    sample = w.bridge.workspace
    source = tmp_path / "synthetic-private.audit"
    alias = tmp_path / "SYNTHETIC-PRIVATE.audit"
    source.write_bytes(app.vault.seal(sample, password))
    monkeypatch.setattr(w.bridge, "password", lambda *args: password)
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(source), "")
    )
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(alias), "")
    )
    perform(w, "ru=false;run('open')")
    assert w.bridge.workspace is not sample and w.bridge.workspace == sample
    perform(w, "run('checkpoint',{label:'Local'})")
    replacement = app.vault.seal(
        sample.change("checkpoint", {"label": "External"}), password
    )
    temporary = tmp_path / "replacement.audit"
    temporary.write_bytes(replacement)
    temporary.replace(source)
    if not alias.exists():
        # Simulate another name for the same current entry on case-sensitive hosts.
        os.link(source, alias)
    assert source.samefile(alias)
    perform(w, "run('write',{kind:'audit',includeDocument:true})")
    assert source.read_bytes() == alias.read_bytes() == replacement
    assert w.bridge.dirty and evaluate(
        w, "$('#toast').textContent.includes('changed outside')"
    )
    assert w.bridge.workspace.history[0].label == "Local"


def test_overwrite_detects_changed_ciphertext_even_with_same_file_metadata(
    preference_window, monkeypatch, tmp_path
):
    """Two saves within one timestamp tick may share inode, size and mtime."""
    from threading import get_ident

    w = preference_window
    worker_threads = []
    digest = desktop_save.ciphertext_digest

    def observed_digest(*args):
        worker_threads.append(get_ident())
        return digest(*args)

    monkeypatch.setattr(desktop_save, "ciphertext_digest", observed_digest)
    password = "temporary synthetic password"
    sample = w.bridge.workspace
    path = tmp_path / "synthetic-private.audit"
    original = app.vault.seal(sample, password)
    updated = sample.model_copy(update={"brief_name": "X" * len(sample.brief_name)})
    assert updated != sample
    replacement = app.vault.seal(updated, password)
    assert len(original) == len(replacement)
    path.write_bytes(original)
    timestamp = int(time.time())
    os.utime(path, (timestamp, timestamp))
    before = app.selected_file(path, False)
    monkeypatch.setattr(w.bridge, "password", lambda *args: password)
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(path), "")
    )
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(path), "")
    )
    perform(w, "ru=false;run('open')")
    assert w.bridge.workspace == sample and not w.bridge.dirty
    perform(w, "run('checkpoint',{label:'Local'})")
    path.write_bytes(replacement)
    os.utime(path, (timestamp, timestamp))
    assert app.selected_file(path, False) == before
    perform(w, "run('write',{kind:'audit',includeDocument:true})")
    assert w.bridge.dirty and evaluate(
        w, "dirty && $('#toast').textContent.includes('changed outside')"
    )
    assert path.read_bytes() == replacement
    assert worker_threads and get_ident() not in worker_threads
    assert w.bridge.workspace.history[0].label == "Local"
    assert list(tmp_path.iterdir()) == [path]


def test_restricted_async_save_excludes_document_and_keeps_dirty(
    preference_window, monkeypatch, tmp_path
):
    w = preference_window
    original = w.bridge.workspace
    assert original.brief_text
    w.bridge.dirty = True
    target = tmp_path / "synthetic.audit"
    password = "temporary synthetic password"
    monkeypatch.setattr(w.bridge, "password", lambda *args: password)
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(target), "")
    )
    perform(w, "run('lock_session')")
    perform(w, "run('write', {kind:'audit',includeDocument:true})")
    result = app.vault.unseal(target.read_bytes(), password)
    assert not result.brief_text and not result.brief_name
    assert result.project == original.project
    assert w.bridge.workspace is original and w.bridge.dirty
    assert evaluate(w, "dirty && state.restricted && !$('#toast').hidden")


def test_async_restore_preserves_draft_on_wrong_password(
    preference_window, monkeypatch, tmp_path
):
    w = preference_window
    original = w.bridge.workspace
    w.bridge.dirty = True
    copy = original.change("document", {"name": "", "text": ""})
    right = "a temporary correct password"
    password = "a temporary wrong password"
    source = tmp_path / "synthetic-private-name.audit"
    source.write_bytes(app.vault.seal(copy, right))
    monkeypatch.setattr(w.bridge, "confirm", lambda: True)
    monkeypatch.setattr(w.bridge, "password", lambda *args: password)
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(source), "")
    )
    perform(w, "run('restore')")
    assert w.bridge.workspace is original and w.bridge.dirty
    assert evaluate(
        w,
        """!$('#toast').hidden && !$('#toast').textContent.includes('synthetic-private-name')""",
    )
    password = right
    perform(w, "run('restore')")
    assert w.bridge.workspace == copy and w.bridge.dirty
    perform(w, "run('open')")
    assert w.bridge.workspace == copy and not w.bridge.dirty


def test_restore_needs_new_working_file_before_complete_save(
    preference_window, monkeypatch, tmp_path
):
    w = preference_window
    password = "temporary synthetic password"
    sample = w.bridge.workspace
    source = target = tmp_path / "synthetic-backup.audit"
    original = app.vault.seal(sample, password)
    source.write_bytes(original)
    prompts = []

    def prompt(confirm=False):
        prompts.append(confirm)
        return password

    monkeypatch.setattr(w.bridge, "password", prompt)
    monkeypatch.setattr(
        app.QFileDialog, "getOpenFileName", lambda *args: (str(source), "")
    )
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(target), "")
    )
    perform(w, "ru=false;run('restore')")
    assert source.read_bytes() == original and w.bridge.dirty
    perform(w, "run('checkpoint',{label:'Recovered'})")
    save = "run('write',{kind:'audit',includeDocument:true})"
    perform(w, save)
    assert prompts == [False] and source.read_bytes() == original
    assert w.bridge.dirty and evaluate(
        w, "dirty && $('#toast').textContent.includes('new name')"
    )
    target = tmp_path / "working.audit"
    perform(w, save)
    assert not w.bridge.dirty and source.read_bytes() == original
    assert app.vault.unseal(target.read_bytes(), password) == w.bridge.workspace
    perform(w, "run('checkpoint',{label:'Revised'})")
    perform(w, save)
    assert not w.bridge.dirty and source.read_bytes() == original
    assert app.vault.unseal(target.read_bytes(), password) == w.bridge.workspace


def test_xlsx_export_does_not_block_or_replace_before_ready(
    preference_window, monkeypatch, tmp_path
):
    from threading import Event

    w = preference_window
    original = w.bridge.workspace
    w.bridge.dirty = True
    file = tmp_path / "synthetic.xlsx"
    previous = b"previous synthetic report"
    file.write_bytes(previous)
    entered, finish = Event(), Event()
    download = type(original).download

    def slow(*args, **kwargs):
        entered.set()
        assert finish.wait(5)
        return download(*args, **kwargs)

    monkeypatch.setattr(type(original), "download", slow)
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(file), "")
    )
    try:
        evaluate(w, "run('write', {kind:'xlsx'})")
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and (
            not entered.is_set() or evaluate(w, "$('#operation').hidden")
        ):
            pause(15)
        assert entered.is_set() and file.read_bytes() == previous
        evaluate(w, "navigate(6)")
        assert evaluate(
            w, "page === 6 && $('main').getAttribute('aria-busy') === 'true'"
        )
    finally:
        finish.set()
    ready(w)
    assert w.bridge.workspace is original and w.bridge.dirty
    assert file.read_bytes().startswith(b"PK")
    assert list(tmp_path.iterdir()) == [file]


def test_failed_write_keeps_close_deferred_error_visible(
    preference_window, monkeypatch, tmp_path
):
    from threading import Event

    w = preference_window
    file = tmp_path / "synthetic.audit"
    previous = b"previous synthetic snapshot"
    file.write_bytes(previous)
    entered, finish = Event(), Event()

    def fail(*args):
        entered.set()
        assert finish.wait(5)
        raise OSError("private name must not show")

    monkeypatch.setattr(desktop_save, "atomic_write", fail)
    monkeypatch.setattr(
        w.bridge, "password", lambda *args: "temporary synthetic password"
    )
    monkeypatch.setattr(
        app.QFileDialog, "getSaveFileName", lambda *args: (str(file), "")
    )
    w.setAttribute(app.Qt.WA_DeleteOnClose, False)
    try:
        evaluate(w, "run('write', {kind:'audit',includeDocument:true})")
        deadline = time.monotonic() + 4
        while not entered.is_set() and time.monotonic() < deadline:
            pause(25)
        assert entered.is_set()
        w.close()
        assert w.isVisible()
    finally:
        finish.set()
    ready(w)
    pause()
    assert w.isVisible() and not w.bridge.dirty and file.read_bytes() == previous
    assert evaluate(
        w, "!$('#toast').hidden && !$('#toast').textContent.includes('private name')"
    )


def test_pdf_verification_runs_off_gui_and_preserves_output_on_failure(
    preference_window, monkeypatch, tmp_path
):
    from threading import Event

    from PySide6.QtCore import QThread

    w = preference_window
    original = w.bridge.workspace
    file = tmp_path / "synthetic.pdf"
    previous = b"previous synthetic report"
    file.write_bytes(previous)
    entered, finish = Event(), Event()
    paint = app.paint_brief
    gui_thread = w.thread()
    flags = []

    def paint_on_gui(*args):
        flags.append(QThread.currentThread() == gui_thread)
        return paint(*args)

    def verify_off_gui(*_args):
        flags.append(QThread.currentThread() != gui_thread)
        entered.set()
        assert finish.wait(5)
        raise desktop_save.BriefFontError

    with monkeypatch.context() as patch:
        patch.setattr(app, "paint_brief", paint_on_gui)
        patch.setattr(desktop_save, "verify_brief", verify_off_gui)
        patch.setattr(app.QFileDialog, "getSaveFileName", lambda *args: (str(file), ""))
        try:
            evaluate(w, "run('write', {kind:'pdf'})")
            deadline = time.monotonic() + 4
            while not entered.is_set() and time.monotonic() < deadline:
                pause(20)
            assert entered.is_set() and flags == [True, True]
            assert file.read_bytes() == previous
            evaluate(w, "navigate(6)")
            assert evaluate(
                w, "page === 6 && $('main').getAttribute('aria-busy') === 'true'"
            )
            assert "error" in json.loads(w.bridge.request('{"op":"demo"}'))
        finally:
            finish.set()
        ready(w)
        assert w.bridge.workspace is original and file.read_bytes() == previous
        assert evaluate(
            w,
            """!$('#toast').hidden &&
            /системные шрифты|system fonts/.test($('#toast').textContent)""",
        )
        assert list(tmp_path.iterdir()) == [file]


@pytest.mark.parametrize("ru,heading", [(False, "Decision"), (True, "Сводка")])
def test_searchable_pdf_import_roundtrip(
    preference_window, monkeypatch, tmp_path, ru, heading
):
    """Use both native file actions and the actual parser process, not a mock."""
    w = preference_window
    path = tmp_path / "synthetic-private-name.pdf"
    for picker in ("getSaveFileName", "getOpenFileName"):
        monkeypatch.setattr(app.QFileDialog, picker, lambda *_: (str(path), ""))
    perform(w, f"ru={json.dumps(ru)};run('write', {{kind:'pdf'}})")
    assert path.read_bytes().startswith(b"%PDF-")
    perform(w, "run('brief')")
    text = "".join(w.bridge.workspace.brief_text.split())
    assert heading in text and w.bridge.workspace.exchange.target in text
    assert w.bridge.workspace.brief_name == "Document PDF"
    assert not evaluate(w, "JSON.stringify(state).includes('synthetic-private-name')")


def test_async_pdf_preserves_searchable_layout_and_restriction(
    preference_window, monkeypatch, tmp_path
):
    from io import BytesIO

    from pypdf import PdfReader

    w = preference_window
    private_address = "synthetic-private@example.invalid"
    project = w.bridge.workspace.project.model_copy(
        update={"name": "Synthetic decision " + private_address}
    )
    assignee, evidence = "Synthetic Private Assignee", "Synthetic evidence kept local"
    w.bridge.workspace = (
        app.Workspace.create(project)
        .change(
            "task",
            {
                "id": "FIN-revenue",
                "assignment": {
                    "Priority": "Highest",
                    "Status": "To Do",
                    "Assignee": assignee,
                },
            },
        )
        .change("document", {"name": "Local evidence", "text": evidence})
    )
    destination = tmp_path / "synthetic.pdf"
    picks = []

    def select(*_args):
        picks.append(True)
        return str(destination), ""

    monkeypatch.setattr(app.QFileDialog, "getSaveFileName", select)
    for ru, heading in ((True, "Сводка"), (False, "Decision")):
        rendered = app.briefing(w.bridge.workspace, ru)
        perform(w, f"ru={json.dumps(ru)};run('write', {{kind:'pdf'}})")
        expected = PdfReader(BytesIO(rendered))
        actual = PdfReader(destination)
        assert len(actual.pages) == len(expected.pages) == 1
        assert actual.pages[0].mediabox == expected.pages[0].mediabox
        text = actual.pages[0].extract_text()
        assert text == expected.pages[0].extract_text()
        assert heading in text and "Synthetic decision" in " ".join(text.split())
        normalized = " ".join(text.split())
        assert all(
            value not in normalized for value in (private_address, assignee, evidence)
        )
        assert_title_visible(destination.read_bytes())
    original = destination.read_bytes()
    perform(w, "run('lock_session');")
    perform(w, "run('write', {kind:'pdf'});")
    assert picks == [True, True]
    assert destination.read_bytes() == original
    assert evaluate(w, "$('#toast').textContent.includes('Restricted mode')")


def test_renderer_only_gets_public_file_operations(preference_window, monkeypatch):
    w = preference_window
    assert evaluate(
        w,
        """["begin_load","stop_load","begin_save","request","preferences"]
             .every(k => typeof api[k] === "function") &&
           ["finish_load","finish_save","paint_prepared_pdf"]
             .every(k => typeof api[k] === "undefined")""",
    )
    before = w.bridge.workspace

    def unexpected_dialog(*args):
        pytest.fail("No picker on the general page request method")

    for method in ("getSaveFileName", "getOpenFileName"):
        monkeypatch.setattr(app.QFileDialog, method, unexpected_dialog)
    for op in ("open", "restore", "import", "brief", "write", "backup"):
        message = json.dumps({"op": op, "data": {"kind": "audit"}})
        assert json.loads(w.renderer_api.request(message)) == {"cancelled": True}
    assert w.bridge.workspace is before
    assert not w.bridge.loading and not w.bridge.saving
    # The normal document-removal button still uses this method.
    perform(w, """run("document", {name: "", text: ""})""")
    assert w.bridge.workspace.brief_text == ""


def test_settings_keep_latest_selection_during_native_write(preference_window):
    w = preference_window
    original = w.bridge.workspace
    perform(
        w,
        """(() => {
            navigate(10);
            function choose(key, value) {
              const el = document.querySelector('[data-pref=' + key + ']');
              el.value = value;
              el.dispatchEvent(new Event('change', {bubbles:true}));
            }
            choose('theme','light');
            choose('language','en');
            choose('restricted_start','on');
            choose('motion','reduced');
            choose('theme','dark');
            choose('sidebar','compact');
        })()""",
    )
    assert w.bridge.prefs.read() == {
        "theme": "dark",
        "language": "en",
        "motion": "reduced",
        "sidebar": "compact",
        "restricted_start": "on",
    }
    assert evaluate(
        w,
        """!savingPref && !pendingPrefs.size && dark && !ru && reducedMotion.matches &&
            $('main h1').textContent === 'Settings' &&
            $('[data-pref=restricted_start]').value === 'on'""",
    )
    assert not w.bridge.restricted and not w.bridge.dirty
    assert w.bridge.workspace is original


def test_preference_failure_does_not_discard_later_choices(
    preference_window, monkeypatch
):
    w = preference_window
    save = w.bridge.prefs.write
    monkeypatch.setattr(
        w.bridge.prefs, "write", lambda k, v: k != "theme" and save(k, v)
    )
    perform(w, "navigate(10);setPref('theme','light');setPref('sidebar','pinned')")
    assert evaluate(
        w,
        """dark && railPinned && $('[data-pref=theme]').value === 'dark'
           && $('[data-pref=sidebar]').value === 'pinned'""",
    )
    assert w.bridge.prefs.read()["sidebar"] == "pinned"


def test_invalid_saved_privacy_setting_is_explained_and_recoverable(preference_window):
    store = preference_window.bridge.prefs.store
    store.setValue("preferences/restricted_start", "unknown old value")
    store.sync()
    w = app.Window()
    try:
        w.show()
        ready(w)
        perform(w, "navigate(10)")
        assert w.bridge.restricted
        assert evaluate(
            w,
            "state.restricted && !$('#privacyFallback').hidden && prefs.restricted_start === 'on'",
        )
        assert "error" in json.loads(
            w.renderer_api.begin_save("csv", False, False, False, False)
        )
        assert evaluate(w, "$('[data-pref=restricted_start]').value === ''")
        perform(
            w,
            """(() => {
                const el = $('[data-pref=restricted_start]');
                el.value = 'on';
                el.dispatchEvent(new Event('change', {bubbles:true}));
            })()""",
        )
        assert w.bridge.restricted and evaluate(w, "$('#privacyFallback').hidden")
        assert store.value("preferences/restricted_start") == "on"
        perform(w, "setPref('restricted_start','off')")
        assert w.bridge.restricted
        assert store.value("preferences/restricted_start") == "off"
    finally:
        w.close()


def test_native_overflow_keeps_keyboard_targets_visible(preference_window):
    w = preference_window
    perform(w, "setPref('motion','reduced')")
    for lang in ("ru", "en"):
        perform(w, f"setPref('language','{lang}')")
        for width, height in ((320, 500), (390, 650), (1280, 720)):
            resize_viewport(w, width, height)
            for chapter in (7, 10):
                perform(w, f"navigate({chapter})")
                result = evaluate(
                    w,
                    """(() => {
                        const root = document.documentElement;
                        const overflow = root.scrollHeight > innerHeight + 1;
                        if (overflow !== (page === 7 || innerWidth < 500)) return "overflow";
                        if (getComputedStyle(root).scrollbarWidth === "none" ||
                            getComputedStyle(root,"::-webkit-scrollbar").display === "none")
                            return "hidden";
                        const nodes = [...document.querySelectorAll(
                            "main button, main select, main input, main summary"
                        )].filter(e => e.offsetWidth && !e.disabled);
                        for (const button of [...nodes, ...nodes.reverse()]) {
                            button.focus();
                            const r = button.getBoundingClientRect();
                            if (!button.contains(document.elementFromPoint(
                                    r.x + r.width / 2, r.y + r.height / 2)))
                                return button.dataset.pref || button.textContent;
                        }
                        if (overflow) {
                            window.scrollTo(0, root.scrollHeight);
                            if (scrollY <= 0) return "bottom";
                        }
                        return "ok";
                    })()""",
                )
                assert result == "ok", (lang, width, chapter, result)


def test_low_power_motion_reserves_space_across_reversals(preference_window):
    w = preference_window
    resize_viewport(w, 1280, 720)
    perform(w, "navigate(7);document.documentElement.setAttribute('data-lean','')")
    assert evaluate(
        w,
        """(() => {
            const field = $('[name=period]');
            field.focus();
            for (let i=0; i<10; i++) {
                const open = i % 2 === 0;
                rail.dispatchEvent(new PointerEvent(open ? 'pointerenter' : 'pointerleave',
                    {pointerType:'mouse'}));
                if (rail.classList.contains('expanded') !== open) return false;
                const grid = $('#workspace');
                for (const effect of grid.getAnimations()) {
                    if (effect.transitionProperty === "grid-template-columns")
                        effect.currentTime = effect.effect.getComputedTiming().endTime / 2;
                }
                if (field !== document.activeElement ||
                    Math.abs(rail.getBoundingClientRect().right - $('main').getBoundingClientRect().left) > 1)
                    return false;
            }
            return true;
        })()""",
    )
    perform(w, "setPref('motion', 'reduced')")
    assert evaluate(
        w,
        """!rail.classList.contains('expanded') && !rail.getAnimations().length &&
            !$('#workspace').getAnimations().length &&
            Math.abs(rail.getBoundingClientRect().right - $('main').getBoundingClientRect().left) < 1""",
    )


def test_adaptive_rail_samples_frames_without_reading_animation_state(
    preference_window,
):
    w = preference_window
    resize_viewport(w, 1366, 768)
    perform(
        w, "prefs.motion='system';updateMotionPreference();navigate(10);motion.stop()"
    )
    perform(
        w,
        """document.documentElement.removeAttribute('data-lean');
        window.restoreRailProbe = (() => {
            const descriptor = Object.getOwnPropertyDescriptor(Animation.prototype, 'playState');
            const request = window.requestAnimationFrame;
            const cancel = window.cancelAnimationFrame;
            window.railStateReads = 0;
            window.railFrameRequests = 0;
            window.railFramesPending = new Set();
            Object.defineProperty(Animation.prototype, 'playState', {
                ...descriptor,
                get() {
                    if (this instanceof CSSTransition &&
                        this.transitionProperty === 'grid-template-columns')
                        railStateReads++;
                    return descriptor.get.call(this);
                },
            });
            window.requestAnimationFrame = (callback) => {
                let frame = request.call(window, (now) => {
                    railFramesPending.delete(frame);
                    callback(now);
                });
                railFramesPending.add(frame);
                railFrameRequests++;
                return frame;
            };
            window.cancelAnimationFrame = (frame) => {
                railFramesPending.delete(frame);
                cancel.call(window, frame);
            };
            return () => {
                Object.defineProperty(Animation.prototype, 'playState', descriptor);
                window.requestAnimationFrame = request;
                window.cancelAnimationFrame = cancel;
            };
        })();""",
    )
    try:
        # Measure a true animated opening, interrupt the close, then switch to
        # reduced motion before the replacement can finish.
        perform(w, "revealRail(true)")
        deadline = time.monotonic() + 3
        while not evaluate(w, "railFrameRequests > 0"):
            assert time.monotonic() < deadline
            pause(20)
        perform(w, "revealRail(false)")
        pause(35)
        perform(w, "revealRail(true)")
        perform(w, "prefs.motion='reduced';updateMotionPreference();revealRail(false)")
        pause(230)
        assert evaluate(
            w,
            """railStateReads === 0 && railFramesPending.size === 0 &&
            !rail.classList.contains('expanded') &&
            Math.abs(rail.getBoundingClientRect().right - $('main').getBoundingClientRect().left) < 1""",
        )
    finally:
        evaluate(w, "restoreRailProbe(); true")


def test_compact_pin_survives_hover_focus_navigation_and_restart(preference_window):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    w = preference_window
    resize_viewport(w, 1280, 720)
    perform(
        w,
        "setPref('motion','reduced'); revealRail(true); $('[data-do=toggleRail]').focus()",
    )
    assert evaluate(
        w,
        """(() => {
        const button = $('[data-do=toggleRail]');
        return document.querySelectorAll('[aria-controls=rail]').length === 1 &&
            !rail.querySelector('button:not([data-do=nav])') &&
            rail.children.length === 1 && rail.firstElementChild.matches('.sections') &&
            Math.abs(rail.getBoundingClientRect().bottom - $('.sections').getBoundingClientRect().bottom) < 1 &&
            button.title === 'Только значки' && button.getAttribute('aria-pressed') === 'false';
    })()""",
    )
    QTest.keyClick(w.focusProxy(), Qt.Key.Key_Return)
    for _ in range(60):
        if w.bridge.prefs.read()["sidebar"] == "compact":
            break
        pause(25)
    ready(w)
    assert w.bridge.prefs.read()["sidebar"] == "compact"
    assert evaluate(
        w,
        """document.activeElement === $('[data-do=toggleRail]') &&
        document.activeElement.title === 'Раскрывать при наведении' &&
        document.activeElement.getAttribute('aria-label') === 'Только значки'""",
    )
    perform(
        w,
        """for(const pointerType of ['mouse','touch','pen'])
            rail.dispatchEvent(new PointerEvent('pointerenter', {pointerType}));
            rail.querySelector('[data-do=nav][data-arg="1"]').focus()""",
    )
    assert evaluate(
        w,
        """!rail.classList.contains('expanded') &&
        $('[data-do=toggleRail]').getAttribute('aria-pressed') === 'true' &&
        !railHint.hidden && railHint.textContent === document.activeElement.title &&
        [...rail.querySelectorAll('button')].every(b => b.title && b.getAttribute('aria-label'))""",
    )
    perform(w, "document.activeElement.click()")
    assert evaluate(
        w, "page === 1 && railHint.hidden && !rail.classList.contains('expanded')"
    )
    resize_viewport(w, 980, 720)
    perform(
        w,
        "$('[data-do=sectionMenu]').click(); $('.sheetNav [data-arg=\"10\"]').click()",
    )
    resize_viewport(w, 1280, 720)
    assert evaluate(
        w,
        """$('[data-pref=sidebar]').value === 'compact' &&
        $('[data-do=toggleRail]').getAttribute('aria-expanded') === 'false'""",
    )
    perform(w, "setPref('language','en')")
    assert evaluate(w, "$('[data-do=toggleRail]').title === 'Auto-expand on hover'")
    fresh = app.Window()
    try:
        fresh.show()
        ready(fresh)
        resize_viewport(fresh, 1280, 720)
        perform(fresh, "revealRail(true)")
        assert evaluate(
            fresh,
            """displayPref('sidebar') === 'compact' &&
            !rail.classList.contains('expanded')""",
        )
        perform(fresh, "$('[data-do=toggleRail]').focus()")
        QTest.keyClick(fresh.focusProxy(), Qt.Key.Key_Space)
        for _ in range(60):
            if fresh.bridge.prefs.read()["sidebar"] == "auto":
                break
            pause(25)
        perform(fresh, "rail.dispatchEvent(new PointerEvent('pointerleave'))")
        assert fresh.bridge.prefs.read()["sidebar"] == "auto"
        assert evaluate(
            fresh,
            """!rail.classList.contains('expanded') &&
            document.activeElement === $('[data-do=toggleRail]') &&
            document.activeElement.title === 'Icons only' &&
            document.activeElement.getAttribute('aria-pressed') === 'false'""",
        )
        perform(fresh, "navigate(10)")
        assert evaluate(fresh, "$('[data-pref=sidebar]').value === 'auto'")
    finally:
        fresh.close()

    reopened = app.Window()
    try:
        reopened.show()
        ready(reopened)
        resize_viewport(reopened, 1280, 720)
        assert evaluate(reopened, "displayPref('sidebar') === 'auto' && !railPinned")
        for event, expected in [("enter", True), ("leave", False)]:
            perform(reopened, f"rail.dispatchEvent(new PointerEvent('pointer{event}'))")
            assert evaluate(reopened, "rail.classList.contains('expanded')") == expected
    finally:
        reopened.close()


def test_sidebar_pin_rolls_back_and_follows_latest_intent(
    preference_window, monkeypatch
):
    w = preference_window
    resize_viewport(w, 1280, 720)
    perform(w, "navigate(10); setPref('sidebar','pinned')")
    with monkeypatch.context() as patch:
        patch.setattr(w.bridge.prefs, "write", lambda *_: False)
        perform(w, "$('[data-do=toggleRail]').click()")
        assert evaluate(
            w,
            """railPinned && rail.classList.contains('expanded') &&
            $('[data-pref=sidebar]').value === 'pinned' &&
            $('[data-do=toggleRail]').getAttribute('aria-pressed') === 'false'""",
        )
    perform(w, """for(let i=0; i<3; i++) $('[data-do=toggleRail]').click()""")
    assert w.bridge.prefs.read()["sidebar"] == "compact"
    assert evaluate(
        w,
        """!railPinned && !rail.classList.contains('expanded') &&
        $('[data-pref=sidebar]').value === 'compact' &&
        $('[data-do=toggleRail]').getAttribute('aria-pressed') === 'true'""",
    )


def test_expand_actions_show_keyboard_focus_on_the_icon(preference_window):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    w = preference_window
    resize_viewport(w, 1360, 768)
    for page, selector in (
        (0, ".chartHead [data-do=expand]"),
        (1, ".caseTitle [data-do=finding]"),
    ):
        perform(w, f"navigate({page}); $('{selector}').focus()")
        for key, opened in ((Qt.Key.Key_Return, True), (Qt.Key.Key_Escape, False)):
            QTest.keyClick(w.focusProxy(), key)
            deadline = time.monotonic() + 3
            while evaluate(w, "!!$('#chart.expanded') || modal.open") != opened:
                assert time.monotonic() < deadline, selector
                pause(15)
            if opened and page == 1:
                continue  # The finding dialog owns focus until Escape.
            assert evaluate(
                w,
                """((b) => {
                    if (b !== document.activeElement || !b.matches(':focus-visible')) return false;
                    const button = getComputedStyle(b), svg = b.querySelector('.icon');
                    const icon = getComputedStyle(svg);
                    if (matchMedia('(forced-colors: active)').matches) return button.outlineStyle !== 'none';
                    return button.outlineStyle === 'none' && button.boxShadow === 'none' &&
                        icon.backgroundColor === 'rgba(0, 0, 0, 0)' && parseFloat(icon.strokeWidth) >= 3 &&
                        !svg.getAnimations().some(a => a.effect.getKeyframes().some(k => k.transform));
                })($('%s'))"""
                % selector,
            )


def test_expanded_chart_keyboard_and_nested_search(preference_window):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    w = preference_window

    def press(key, expected, modifier=Qt.KeyboardModifier.NoModifier):
        QTest.keyClick(w.focusProxy(), key, modifier)
        deadline = time.monotonic() + 3
        while not evaluate(w, expected):
            assert time.monotonic() < deadline, expected
            pause(15)

    keys = Qt.Key
    for page, width in ((0, 390), (2, 1366)):
        resize_viewport(w, width, 650)
        perform(w, f"navigate({page});$('#chart [data-do=expand]').focus()")
        expand = "document.activeElement === $('#chart [data-do=expand]')"
        plot = "document.activeElement === $('#chart figure')"
        first = "document.activeElement === $('#chart button')"
        press(keys.Key_Return, "!!$('#chart.expanded') && " + expand)
        press(keys.Key_Tab, plot)
        press(keys.Key_Tab, first)
        if page == 0:
            # Previously this activated a finding underneath the chart.
            press(keys.Key_Return, "!modal.open && !!$('#chart.expanded') && " + first)
        press(keys.Key_Tab, plot, Qt.KeyboardModifier.ShiftModifier)
        press(keys.Key_Right, "!$('figure output').hidden")
        press(
            keys.Key_K,
            "modal.open && document.activeElement === $('#jump')",
            Qt.KeyboardModifier.ControlModifier,
        )
        press(keys.Key_Escape, "!modal.open && !!$('#chart.expanded') && " + plot)
        press(keys.Key_Escape, "!$('#chart.expanded') && " + expand)
        assert evaluate(
            w,
            """(() => {
                const b = document.activeElement, r = b.getBoundingClientRect();
                return b.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
            })()""",
        )


def test_sorting_and_chart_interaction_do_not_move_unrelated_controls(
    preference_window,
):
    w = preference_window
    resize_viewport(w, 1366, 768)
    perform(w, "navigate(10);motion.stop()")
    assert evaluate(
        w,
        """(() => {
            navigate(0);
            const marker = document.getAnimations().find(a => a.id === "chapter");
            if (marker) {
                marker.pause();
                marker.currentTime = 110;
                const current = rail.querySelector("[aria-current]");
                const origin = motion.marker(current, "::after");
                $("#chart nav button:nth-child(2)").click();
                if (Math.abs(origin) < 10 || marker.playState === "idle" ||
                    origin !== motion.marker(current, "::after")) return false;
            }
            navigate(7);
            const table = $(".table");
            const widths = () => [...table.querySelectorAll("th")].map(e => e.offsetWidth).join();
            const before = widths();
            for (const index of [2,2,1]) {
                table.querySelectorAll(".sort")[index].click();
                if (widths() !== before || !table.querySelector("th[aria-sort]")) return false;
            }
            return true;
        })()""",
    )


def test_short_rail_and_narrow_amounts_hold_their_guides(preference_window):
    w = preference_window
    perform(w, "setPref('motion','reduced')")
    for height in (500, 680, 720, 768):
        resize_viewport(w, 1280, height)
        assert evaluate(
            w,
            """[false,true].every(open => {
                pinRail(open);
                const list = $('.sections');
                const center = el => {
                    const b = el.getBoundingClientRect();
                    return b.left + b.width / 2;
                };
                const axis = center($('[data-do=toggleRail] svg'));
                const icons = [...list.querySelectorAll('button svg')];
                return icons.length === 11 &&
                    icons.every(icon => Math.abs(center(icon) - axis) <= 1) &&
                    list.scrollWidth <= list.clientWidth + 1 &&
                    (innerHeight < 600 ? list.scrollHeight > list.clientHeight
                        : list.scrollHeight <= list.clientHeight + 1);
            })""",
        ), height
    resize_viewport(w, 390, 650)
    perform(w, "navigate(9)")
    assert evaluate(
        w,
        """(() => {
            const table = $('.economicsSheet table');
            const edge = cell => cell.getBoundingClientRect().right -
                parseFloat(getComputedStyle(cell).paddingRight);
            return [...table.tBodies[0].rows].every(row => [1,2].every(i =>
                Math.abs(edge(row.cells[i]) - edge(table.rows[0].cells[i])) < 1));
        })()""",
    )


def test_sticky_guides_keep_keyboard_focus_visible(preference_window):
    w = preference_window
    perform(w, "setPref('motion','reduced')")
    visible = """selector => {
        const nodes = [...document.querySelectorAll(selector)];
        return nodes.length > 1 && [...nodes, ...nodes.reverse()].every(node => {
            node.focus();
            const r = node.getBoundingClientRect();
            return node.contains(document.elementFromPoint(
                r.left + r.width / 2, r.top + r.height / 2));
        });
    }"""
    resize_viewport(w, 1152, 680)
    perform(w, "setPref('language','en')")
    perform(w, "pinRail(true);navigate(1)")
    assert evaluate(w, f"({visible})('.register .ledgerRow')")
    w.browser.settings().setFontSize(
        app.QWebEngineSettings.FontSize.MinimumFontSize, 17
    )
    perform(w, "setPref('language','ru')")
    perform(w, "navigate(3);$('main [data-do=risk]').click()")
    assert evaluate(
        w,
        """Math.abs($('[name=Strategy]').getBoundingClientRect().top -
            $('[name=ReviewDate]').getBoundingClientRect().top) < 1""",
    )
    perform(w, "modal.close()")
    resize_viewport(w, 390, 650)
    perform(w, "navigate(2)")
    assert evaluate(w, f"({visible})('.scenarioSheet + .table .sort')")


def test_chart_tracks_the_frame_during_rail_and_series_changes(preference_window):
    w = preference_window
    resize_viewport(w, 1280, 832)
    perform(w, "prefs.motion='reduced';updateMotionPreference();navigate(0)")
    assert evaluate(
        w,
        """(() => {
            const figure = $('#chart figure');
            const left = $('#chart .chartHead').getBoundingClientRect().left;
            const y = figure.getBoundingClientRect().top;
            pinRail(true);
            return $('#chart .chartHead').getBoundingClientRect().left > left &&
                Math.abs(figure.getBoundingClientRect().top-y)<1;
        })()""",
    )
    perform(w, "pinRail(false);prefs.motion='system';updateMotionPreference()")
    assert evaluate(
        w,
        """(() => {
            const chart = $('#chart'), plot = chart.querySelector('figure');
            const svg = plot.querySelector('svg');
            const tabs = chart.querySelectorAll('nav button');
            return [1,2,0,2,1,0].every(i => {
                tabs[i].click();
                const frame = svg.viewBox.baseVal;
                return frame.width === plot.clientWidth && frame.height === plot.clientHeight &&
                  [...svg.querySelectorAll('.trend')].every(line =>
                    getComputedStyle(line).markerEnd !== 'none');
            });
        })()""",
    )


def test_rail_resize_keeps_chart_legend_when_series_do_not_change(preference_window):
    w = preference_window
    resize_viewport(w, 1366, 768)
    perform(
        w,
        "setPref('motion','reduced'); navigate(2); window.priorLegend=$('.legend span')",
    )
    for mode in ("pinned", "auto"):
        perform(w, f"setPref('sidebar','{mode}')")
        deadline = time.monotonic() + 3
        while not evaluate(
            w,
            "$('#chart figure svg').viewBox.baseVal.width === $('#chart figure').clientWidth",
        ):
            assert time.monotonic() < deadline
            pause(15)
        assert evaluate(
            w,
            """priorLegend.isConnected && $('.legend span') === priorLegend &&
                $('.legend .currentCase').textContent === t(chosen)""",
        )


def test_sort_and_drawer_never_cross_the_resting_edge(preference_window):
    w = preference_window
    resize_viewport(w, 1280, 832)
    perform(w, "navigate(9)")
    assert evaluate(
        w,
        """(() => {
            const column = document.querySelectorAll('main .sort')[1];
            for (let i=0; i<4; i++) {
                column.click();
                for (const row of document.querySelectorAll('main tbody tr')) {
                    if (row.getAnimations().some(a => a.effect.getKeyframes().some(k =>
                        k.transform || k.translate || k.scale))) return false;
                }
            }
            return !!$('main [aria-sort=descending]');
        })()""",
    )
    evaluate(
        w,
        """Object.defineProperty(reducedMotion, "matches", {value:false, configurable:true});
        document.documentElement.removeAttribute('data-lean');
        navigate(5);
        $('main [data-do=task]').click();
        queueMicrotask(() => {
            const entrance = modal.getAnimations().find(a => a.id === "surface");
            window.steady = false;
            if (!entrance) return;
            entrance.pause();
            let previous = Infinity;
            window.steady = [0,.28,.52,.7,.88,1].every(fraction => {
                entrance.currentTime = fraction * entrance.effect.getTiming().duration;
                const m = new DOMMatrixReadOnly(getComputedStyle(modal).transform);
                const steady = Math.abs(m.m11-1) < .001 && Math.abs(m.m22-1) < .001 &&
                    Math.abs(m.m42) < .01 && m.m41 >= -.01 && m.m41 <= previous+.01;
                previous = m.m41;
                return steady;
            });
        });""",
    )
    try:
        assert evaluate(w, "window.steady")
    finally:
        perform(w, "modal.close();delete window.steady;delete reducedMotion.matches")


def test_paging_preserves_the_active_inspector_opener(preference_window):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    w = preference_window
    resize_viewport(w, 1280, 832)
    perform(w, "navigate(1); $('.inspector [data-do=finding]').focus()")
    for key, expected in (
        (Qt.Key.Key_Return, "modal.open"),
        (Qt.Key.Key_Return, "$('.evidencePager span').textContent.startsWith('2')"),
        (Qt.Key.Key_Escape, "!modal.open"),
    ):
        if evaluate(w, "modal.open") and key == Qt.Key.Key_Return:
            perform(w, "$('.evidencePager button:nth-of-type(2)').focus()")
        QTest.keyClick(w.focusProxy(), key)
        deadline = time.monotonic() + 3
        while not evaluate(w, expected):
            assert time.monotonic() < deadline, expected
            pause(15)
    assert evaluate(
        w,
        """document.activeElement === $('.inspector [data-do=finding]') &&
           document.activeElement.dataset.arg === $('.ledgerRow[aria-current]').dataset.arg &&
           document.activeElement.matches(':focus-visible')""",
    )


def test_reported_month_limits_plan_and_preserves_input(preference_window):
    w = preference_window
    perform(w, "run('actual',{month:8,inputs:state.actuals[1]})")
    original = w.bridge.workspace
    for ru, width in ((True, 800), (False, 390)):
        resize_viewport(w, width, 600)
        perform(w, f"ru={str(ru).lower()}; run('view')")
        perform(
            w,
            "editor('project');$('[name=months]').value='6';$('form').requestSubmit()",
        )
        assert evaluate(
            w,
            """modal.open && document.activeElement === $('[name=months]') &&
                $('[name=months]').getAttribute('aria-invalid') === 'true' &&
                $('[name=months]').value === '6' && $('#error').textContent.includes('8') &&
                $('[name=months]').getBoundingClientRect().bottom <= $('#error').getBoundingClientRect().top""",
        )
        assert w.bridge.workspace is original and w.bridge.dirty
        perform(w, "modal.close()")
    perform(
        w, "editor('project');$('[name=months]').value='8';$('form').requestSubmit()"
    )
    assert evaluate(
        w,
        "!modal.open && state.months.length===8 && state.comparisons.at(-1).Month===8",
    )
    perform(w, "navigate(9);$('[data-do=cohort][data-arg=B2B]').click()")
    perform(w, "$('[data-do=forgetCohort]').click();$('[data-do=clearCohort]').click()")
    assert evaluate(
        w,
        """(() => {
            const rows = [...$('.economicsSheet tbody').rows];
            const amount = k => rows.find(r => r.cells[0].textContent===t(k)).cells[1].textContent;
            return !state.cohorts.B2B && amount('MRR')===money(9000) &&
                amount('ARR')===money(108000) && amount('CAC')==='N/A' && amount('LTV')==='N/A';
        })()""",
    )


def test_month_one_assignment_stays_out_of_missing_data(preference_window):
    w = preference_window
    resize_viewport(w, 1320, 800)
    perform(
        w,
        """navigate(5);
        $('[data-do=task][data-arg="2"]').click();
        $('[name=Comment]').value='<b>Not HTML</b>';
        $('form').requestSubmit()""",
    )
    perform(
        w,
        """navigate(1);editor('project');
        $('[name=revenue]').value='';$('form').requestSubmit()""",
    )
    assert evaluate(w, "state.issues.some(f=>f.ID==='INFO-revenue')")
    perform(w, "$('[data-do=filter][data-arg=Information]').click()")
    assert evaluate(
        w,
        """$('.ledgerRow').title === 'INFO-revenue' &&
        !$('.inspector [data-do=task]')""",
    )
    perform(
        w,
        """editor('project');$('[name=revenue]').value='15000';$('form').requestSubmit()""",
    )
    assert evaluate(
        w,
        """filter==='All' && !!$('.ledgerRow[title=FIN-revenue]') &&
        state.actions.some(a=>a.Related==='FIN-revenue' && !a.Comment && a.Status==='To Do')""",
    )
    perform(w, "navigate(5);$('.inactiveAssignments summary').click()")
    assert evaluate(
        w,
        """$('.inactiveAssignments').open &&
        $('.inactiveAssignments').innerText.includes('<b>Not HTML</b>') &&
        !$('.inactiveAssignments button') && !$('.inactiveAssignments .item')""",
    )


def test_project_drawer_keeps_backdrop_still(preference_window):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    w = preference_window
    resize_viewport(w, 1366, 768)
    x, y = json.loads(
        evaluate(
            w,
            """(() => {
                const b = $('.commands [data-do=project]').getBoundingClientRect();
                window.addEventListener("click", e => queueMicrotask(() => {
                    const shade = getComputedStyle(modal, "::backdrop");
                    const r = modal.getBoundingClientRect();
                    const edge = document.body.getBoundingClientRect().right;
                    window.firstFrame = e.isTrusted && modal.matches(":modal.drawer")
                        && shade.animationName === "none" && shade.opacity === "1"
                        && getComputedStyle(modal).opacity === "1"
                        && getComputedStyle(modal).transform === "none"
                        && !modal.getAnimations().length
                        && getComputedStyle(document.body).overflowX === "clip"
                        && Math.abs(r.right - innerWidth) <= 1 && Math.abs(edge - r.left) <= 1;
                }), {once: true});
                return JSON.stringify([Math.round(b.x + b.width/2), Math.round(b.y + b.height/2)]);
            })()""",
        )
    )
    QTest.mouseClick(
        w.focusProxy() or w,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(x, y),
    )
    deadline = time.monotonic() + 3
    while not evaluate(w, "modal.open && !modal.getAnimations().length"):
        assert time.monotonic() < deadline
        pause(35)
    assert evaluate(w, "window.firstFrame")
    assert evaluate(
        w,
        """modal.matches(":modal.drawer") && getComputedStyle(modal).transform === "none"
            && getComputedStyle(modal, "::backdrop").opacity === "1"
            && modal.contains(document.activeElement)""",
    )
    # Match the reported state: selected CAPEX over the forecast chart.
    perform(
        w,
        """const capex = modal.querySelector('[name=investment]');
        capex.focus(); capex.select()""",
    )
    assert evaluate(
        w,
        """document.activeElement === capex && capex.selectionStart === 0 &&
            capex.selectionEnd === capex.value.length && capex.value === '45000'""",
    )
    # A DOM hit-test alone cannot detect missing pixels in a composited panel.
    # Both gutters are solid from the title to the actions, even when scrolled.
    deadline = time.monotonic() + 3
    while True:
        pause(80)
        image = w.grab().toImage()
        scale = image.devicePixelRatio()
        if all(
            image.pixelColor(round(x * scale), round(y * scale)).name() == "#242426"
            for x in (w.width() - 548, w.width() - 15)
            for y in range(12, w.height() - 12, 8)
        ):
            break
        assert time.monotonic() < deadline, "Incomplete project editor paint"
    QTest.keyClick(w.focusProxy() or w, Qt.Key.Key_Escape)
    deadline = time.monotonic() + 3
    while evaluate(w, "modal.open"):
        assert time.monotonic() < deadline
        pause(35)
    assert evaluate(w, "document.activeElement.matches('.commands [data-do=project]')")


def test_project_editor_owns_scrolling_and_field_focus(preference_window):
    w = preference_window
    for width, height, op, reduced in (
        (1280, 640, "project", False),
        (390, 540, "new", True),
        (320, 280, "project", False),
    ):
        resize_viewport(w, width, height)
        perform(
            w,
            f"""prefs.motion = '{"reduced" if reduced else "system"}';
            updateMotionPreference(); navigate(0)""",
        )
        opener = "[data-do=files]" if op == "new" else ".commands [data-do=project]"
        perform(
            w,
            f"""window.chartWidth = $('#chart').clientWidth;
                window.editorSource = $('{opener}');
                editorSource.focus({{preventScroll:true}}); editorSource.click();"""
            + ("$('dialog [data-do=new]').click()" if op == "new" else ""),
        )
        assert evaluate(
            w,
            """(() => {
                const flow = $('.editorFlow');
                const title = $('dialog form').firstElementChild;
                const actions = $('dialog form').lastElementChild;
                if (!modal.matches(':modal.projectEditor') || !modal.contains(document.activeElement)
                    || Math.abs($('#chart').clientWidth - window.chartWidth) > 1
                    || !flow || flow.clientHeight >= flow.scrollHeight
                    || flow.scrollWidth > flow.clientWidth + 1
                    || [title, actions].some(node => getComputedStyle(node).position !== 'static')) return false;
                const rect = node => node.getBoundingClientRect();
                const top = rect(title).bottom, bottom = rect(actions).top;
                const tabs = [...modal.querySelectorAll('[data-do=tab]')];
                return tabs.length === 4 && [...tabs, tabs[0]].every(tab => {
                    tab.click();
                    if (flow.scrollTop !== 0 || !tab.classList.contains('active')) return false;
                    const fields = [...flow.querySelectorAll('input, select')].filter(n => n.offsetWidth);
                    return fields.length && [...fields, ...fields.reverse()].every(field => {
                        field.focus();
                        const box = rect(field);
                        return document.activeElement === field && modal.scrollTop === 0 &&
                            box.top >= top - 1 && box.bottom <= bottom + 1 &&
                            rect(title).bottom === top && rect(actions).top === bottom &&
                            getComputedStyle(field.parentElement).transform === 'none';
                    });
                });
            })()""",
        ), (width, height)
        if width == 1280:
            perform(w, "$('[name=investment]').focus()")
            resize_viewport(w, 390, 540)
            deadline = time.monotonic() + 3
            while not evaluate(
                w,
                """(() => {
                const f = document.activeElement;
                const view = $('.editorFlow').getBoundingClientRect();
                const box = f.getBoundingClientRect();
                return f.name === "investment" && box.top >= view.top - 1 &&
                    box.bottom <= view.bottom + 1;
            })()""",
            ):
                assert time.monotonic() < deadline, "Field moved out of the editor"
                pause(30)
        perform(w, "$('dialog .close').click()")
        assert evaluate(
            w,
            """!modal.open && document.activeElement === editorSource &&
                getComputedStyle(document.body).overflowX !== 'clip'""",
        )

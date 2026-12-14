"""Offline desktop entry point. No socket server and no remote resources."""

import base64
import json
import os
import secrets
import sys
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from pydantic import ValidationError

from project_auditor import corporate, vault
from project_auditor.currency import input_rate
from project_auditor.desktop_security import (
    FileSelectionError,
    choose_file,
    configure_renderer,
    selected_file,
)
from project_auditor.files import MAX_RECORD_BYTES
from project_auditor.import_worker import ImportRejected, read_complex
from project_auditor.language import EN, FIELDS, RU, translate
from project_auditor.models import Project
from project_auditor.preferences import Preferences
from project_auditor.workspace import Workspace

# Load Pydantic models before Qt installs its import hooks.
# isort: split
from PySide6.QtCore import (
    QFile,
    QIODevice,
    QObject,
    QRect,
    QSettings,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QCursor, QIcon
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
    qWebEngineChromiumSecurityPatchVersion,
    qWebEngineVersion,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QMessageBox,
)

from project_auditor.briefing import briefing, paint_brief
from project_auditor.desktop_load import (
    LoadWork,
    ProjectSource,
    imported_workspace,
    load_bytes,
    record_load_failure,
    response,
)
from project_auditor.desktop_save import (
    EXTENSIONS,
    DestinationExists,
    ExportOverwrite,
    PartialOverwrite,
    PdfPreparation,
    ProjectChanged,
    RestoredBackupOverwrite,
    SaveWork,
    has_document,
    output_path,
    save_error,
)

configure_renderer(os.environ)
ROOT = Path(__file__).resolve().parent
FILTERS = {
    "import": "Project (*.json *.csv *.xlsx)",
    "brief": "Document (*.pdf *.txt *.docx)",
    "open": "Project Auditor (*.audit);;All files (*)",
}


class Offline(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        if info.requestUrl().scheme() not in ("data", "about"):
            info.block(True)


class Page(QWebEnginePage):
    def __init__(self, profile, parent):
        super().__init__(profile, parent)
        self.initial_load = True

    def acceptNavigationRequest(self, url, kind, main):
        # The native bridge belongs to exactly one bundled page.
        if self.initial_load and main and url.scheme() in ("data", "about"):
            self.initial_load = False
            return True
        return False

    def chooseFiles(self, *args):
        # The application uses native file dialogs, never HTML file inputs.
        return []

    def javaScriptConsoleMessage(self, *args):
        # Never forward document or project data to the terminal.
        pass


class Cancelled(Exception):
    pass


class RendererAPI(QObject):
    """Only these application commands belong on the bundled page's channel."""

    loadFinished = Signal(str)

    def __init__(self, bridge):
        super().__init__(bridge)
        self._native = bridge
        bridge.loadFinished.connect(self.loadFinished.emit)

    @Slot(str, str, result=str)
    def preferences(self, key, value):
        return self._native.preferences(key, value)

    @Slot(str, bool, result=str)
    def begin_load(self, op, ru):
        return self._native.begin_load(op, ru)

    @Slot()
    def stop_load(self):
        self._native.stop_load()

    @Slot(str, bool, bool, bool, bool, result=str)
    def begin_save(self, kind, backup, include_document, include_assignees, ru):
        return self._native.begin_save(
            kind, backup, include_document, include_assignees, ru
        )

    @Slot(str, result=str)
    def request(self, message):
        return self._native.request(message, from_renderer=True)


class Bridge(QObject):
    loadFinished = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.window = parent
        self.workspace = Workspace.pilot()
        # Native memory only. Never persist the path or put it on WebChannel.
        self.source = None
        self.dirty = False
        self.loading = None
        self.saving = None
        self.pdf_preparation = None
        self.picking = False
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.pool.setExpiryTimeout(1000)
        self.prefs = Preferences(QSettings("Project Auditor", "Desktop"))
        settings = self.prefs.read()
        self.ru = settings["language"] == "ru"
        # The renderer cannot relax this per-process launch policy.
        self.restricted = (
            os.environ.get("PROJECT_AUDITOR_RESTRICTED", "0") != "0"
            or settings["restricted_start"] == "on"
        )

    @Slot(str, str, result=str)
    def preferences(self, key, value):
        if key and (
            self.picking or self.loading is not None or self.saving is not None
        ):
            return self.io_busy()
        if key and not self.prefs.write(key, value):
            return json.dumps(
                {
                    "error": self.text(
                        "Could not save this app preference. Check your user settings permissions.",
                        "Не удалось сохранить настройку. Проверьте права доступа к настройкам пользователя.",
                    )
                }
            )
        values = self.prefs.read()
        return json.dumps(
            {"values": values, "privacyFallback": self.prefs.privacy_fallback}
        )

    def response(self, workspace, dirty, view=None):
        return response(workspace, dirty, self.ru, self.restricted, view)

    def text(self, en, ru):
        return ru if self.ru else en

    def confirm(self):
        if not self.dirty:
            return True
        return (
            QMessageBox.question(
                self.window,
                "Project Auditor",
                self.text(
                    "Discard unsaved changes?", "Отменить несохранённые изменения?"
                ),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        )

    def password(self, confirm=False):
        def ask(prompt):
            prompt_box = QInputDialog(self.window)
            prompt_box.setWindowTitle("Project Auditor")
            prompt_box.setLabelText(prompt)
            prompt_box.setTextEchoMode(QLineEdit.Password)
            # Set the hints on the actual editor. Some platform plugins
            # discard them when using the static getText convenience method.
            hints = (
                Qt.InputMethodHint.ImhHiddenText
                | Qt.InputMethodHint.ImhSensitiveData
                | Qt.InputMethodHint.ImhNoPredictiveText
                | Qt.InputMethodHint.ImhNoAutoUppercase
            )
            prompt_box.setInputMethodHints(hints)
            editor = prompt_box.findChild(QLineEdit)
            if editor:
                editor.setInputMethodHints(hints)
            try:
                if not prompt_box.exec():
                    raise Cancelled
                return prompt_box.textValue()
            finally:
                prompt_box.setTextValue("")
                prompt_box.deleteLater()

        password = ask(
            self.text(
                "Project password (12+ characters)", "Пароль проекта (от 12 символов)"
            )
        )
        if confirm and (
            len(password) < 12
            or not password.strip()
            or password != ask(self.text("Repeat password", "Повторите пароль"))
        ):
            raise ValueError("Password mismatch")
        return password

    def pick_file(self, op):
        filename, _ = choose_file(
            QFileDialog.getOpenFileName,
            self.window,
            self.text("Open file", "Открыть файл"),
            "",
            FILTERS[op],
            "",
            QFileDialog.Option.DontResolveSymlinks,
        )
        if not filename:
            raise Cancelled
        return Path(filename)

    def read(self, op):
        return self._read_with_source(op)[0]

    def _read_with_source(self, op, *, restored=False):
        file = self.pick_file(op)
        data, version = load_bytes(file, op, self.restricted)
        if op == "open":
            vault.check_header(data)
            return vault.unseal(data, self.password()), ProjectSource(
                file, version, sha256(data).digest(), restored=restored
            )
        return imported_workspace(file, op, self.workspace, data)[0], None

    def io_busy(self):
        return json.dumps(
            {
                "error": self.text(
                    "Wait for the current file operation to finish.",
                    "Дождитесь завершения операции с файлом.",
                )
            },
            ensure_ascii=False,
        )

    @Slot(str, bool, result=str)
    def begin_load(self, op, ru):
        if self.picking or self.loading is not None or self.saving is not None:
            return self.io_busy()
        if op not in ("import", "brief", "open", "restore"):
            return '{"cancelled":true}'
        self.ru = ru
        self.picking = True
        encrypted = password = version = None
        try:
            if op != "brief" and not self.confirm():
                raise Cancelled
            opening = op in ("open", "restore")
            file = self.pick_file("open" if opening else op)
            if opening:
                encrypted, version = load_bytes(file, "open", self.restricted)
                vault.check_header(encrypted)
                password = self.password()
        except Cancelled:
            return '{"cancelled":true}'
        except (OSError, ValueError):
            return json.dumps(
                {
                    "error": self.text(
                        "Could not read the file. Check its format and size.",
                        "Не удалось прочитать файл. Проверьте формат и размер.",
                    )
                },
                ensure_ascii=False,
            )
        finally:
            self.picking = False
        try:
            self.loading = LoadWork(
                file,
                op,
                self.workspace,
                ru,
                self.restricted,
                encrypted,
                password,
                version,
            )
            self.loading.signals.done.connect(
                self.finish_load, Qt.ConnectionType.QueuedConnection
            )
            self.pool.start(self.loading)
        except Exception as exc:
            # run() will not execute its cleanup if Qt cannot queue the job.
            if self.loading is not None:
                self.loading.clear_inputs()
                self.loading = None
            record_load_failure(exc)
            return json.dumps(
                {
                    "error": self.text(
                        "Could not start loading the file. Try again.",
                        "Не удалось начать загрузку файла. Повторите попытку.",
                    )
                },
                ensure_ascii=False,
            )
        return '{"pending":true}'

    @Slot()
    def stop_load(self):
        if self.loading is not None:
            self.loading.stop.set()

    @Slot(object, str)
    def finish_load(self, candidate, result):
        work = self.loading
        if work is None:
            return
        if work.stop.is_set():
            result = '{"cancelled":true}'
        elif candidate is not None:
            self.workspace = candidate
            if work.op in ("open", "restore"):
                self.source = work.source
            elif work.op == "import":
                self.source = None
            self.dirty = work.op != "open"
        self.loading = None
        self.loadFinished.emit(result)

    def pick_backup(self):
        filename, _ = choose_file(
            QFileDialog.getSaveFileName,
            self.window,
            self.text("Create a new backup", "Создать резервную копию"),
            "backup-" + secrets.token_hex(4) + ".audit",
            FILTERS["open"].split(";;")[0],
            "",
            QFileDialog.Option.DontResolveSymlinks,
        )
        if not filename:
            raise Cancelled
        target = output_path(filename, "audit")
        if selected_file(target, self.restricted) is not None:
            raise FileExistsError
        return target

    def pick_output(self, kind, include_document=False):
        if kind not in EXTENSIONS:
            raise ValueError
        if self.restricted and kind != "audit":
            raise ValueError("Restricted export")
        ext = EXTENSIONS[kind]
        name = (
            "tasks"
            if kind == "jira"
            else "project"
            if kind in ("audit", "json")
            else "review"
        )
        filename, _ = choose_file(
            QFileDialog.getSaveFileName,
            self.window,
            self.text("Save file", "Сохранить файл"),
            name + ext,
            f"{ext[1:].upper()} (*{ext})",
            "",
            QFileDialog.Option.DontResolveSymlinks,
        )
        if not filename:
            raise Cancelled
        target = output_path(filename, kind)
        previous = selected_file(target, self.restricted)
        if target != Path(filename) and previous is not None:
            raise DestinationExists
        expected_digest = self.check_destination(
            target, previous, kind, include_document
        )
        return target, previous, expected_digest

    def check_destination(self, target, previous, kind, include_document):
        if self.source is None:
            return
        path, version = self.source.path, self.source.version
        if target != path:
            if previous is None:
                return
            # A different spelling may name the same file, even after another
            # window atomically replaced it. Compare both old and current IDs.
            current = selected_file(path, self.restricted)
            if previous[:2] != version[:2] and (
                current is None or previous[:2] != current[:2]
            ):
                return
            if current != version:
                raise ProjectChanged
        if previous != version:
            raise ProjectChanged
        # The open dialog also accepts legacy names via "All files".
        if kind != "audit":
            raise ExportOverwrite
        if self.source.restored:
            raise RestoredBackupOverwrite
        if (self.restricted or not include_document) and has_document(self.workspace):
            raise PartialOverwrite
        return self.source.digest

    @contextmanager
    def _save_job(self, kind, backup, include_document, include_assignees):
        # Native dialogs enter a nested Qt event loop. Guard both entry points
        # until the synchronous commit returns or the worker owns the session.
        if self.picking or self.loading is not None or self.saving is not None:
            raise Cancelled
        self.picking = True
        try:
            if backup:
                kind = "audit"
                target, previous, digest = self.pick_backup(), None, None
            else:
                target, previous, digest = self.pick_output(kind, include_document)
            yield SaveWork(
                path=target,
                previous=previous,
                workspace=self.workspace,
                password=self.password(True) if kind == "audit" else None,
                backup=backup,
                include=include_document,
                dirty=self.dirty,
                ru=self.ru,
                restricted=self.restricted,
                kind=kind,
                include_assignees=include_assignees,
                expected_digest=digest,
            )
        finally:
            self.picking = False

    def _apply_save(self, work, dirty):
        if dirty is None:
            return
        if work.saved_source is not None:
            self.source = work.saved_source
        self.dirty = dirty

    def backup(self, include_document):
        with self._save_job("audit", True, include_document, False) as work:
            self._apply_save(work, work.execute())

    def write(self, kind, *, include_document=False, include_assignees=False):
        with self._save_job(kind, False, include_document, include_assignees) as work:
            if kind == "pdf":
                work.pdf_payload = paint_brief(
                    work.workspace, work.ru, work.workspace.analysis(work.ru)
                )
            self._apply_save(work, work.execute())

    @Slot(str, bool, bool, bool, bool, result=str)
    def begin_save(self, kind, backup, include_document, include_assignees, ru):
        if self.picking or self.loading is not None or self.saving is not None:
            return self.io_busy()
        self.ru = ru
        if not backup and kind not in EXTENSIONS:
            return '{"cancelled":true}'
        try:
            with self._save_job(
                kind, backup, include_document, include_assignees
            ) as work:
                self.saving = work
                work.signals.done.connect(
                    self.finish_save, Qt.ConnectionType.QueuedConnection
                )
                if work.kind == "pdf":
                    preparation = PdfPreparation(work.workspace, ru)
                    self.pdf_preparation = preparation
                    preparation.signals.done.connect(
                        self.paint_prepared_pdf, Qt.ConnectionType.QueuedConnection
                    )
                    self.pool.start(preparation)
                else:
                    self.pool.start(work)
        except Cancelled:
            return '{"cancelled":true}'
        except Exception as exc:
            if self.saving is not None:
                self.saving.password = None
            self.saving = self.pdf_preparation = None
            return save_error(exc, backup, ru)
        return '{"pending":true}'

    @Slot(object, str)
    def paint_prepared_pdf(self, view, error):
        preparation = self.pdf_preparation
        self.pdf_preparation = None
        work = self.saving
        if preparation is None or work is None:
            return
        if error:
            self.finish_save(None, error)
            return
        try:
            # Keep all Qt font and paint operations on the GUI thread.
            work.pdf_payload = paint_brief(work.workspace, work.ru, view)
            self.pool.start(work)
        except Exception as exc:
            self.finish_save(None, save_error(exc, False, work.ru))

    @Slot(object, str)
    def finish_save(self, dirty, result):
        if self.saving is None:
            return
        self._apply_save(self.saving, dirty)
        self.saving = None
        self.loadFinished.emit(result)

    def request(self, message, *, from_renderer=False):
        if self.picking or self.loading is not None or self.saving is not None:
            return self.io_busy()
        try:
            if from_renderer and len(message) > MAX_RECORD_BYTES:
                raise Cancelled
            req = json.loads(message)
            op = req["op"]
            data = req.get("data", {})
            if from_renderer:
                # The desktop's UI always uses the dedicated asynchronous file
                # methods. Keep synchronous operations for native callers only.
                if op in FILTERS or op in ("restore", "write", "backup"):
                    raise Cancelled
                if op == "document" and data != {"name": "", "text": ""}:
                    raise Cancelled
            self.ru = req.get("ru", True)
            if (
                op in ("demo", "open", "import", "new", "template", "restore")
                and not self.confirm()
            ):
                raise Cancelled
            if op == "compare_reviews":
                comparison = self.workspace.compare_versions(
                    data["earlier"], data["later"]
                )
                return json.dumps({"comparison": comparison}, default=str)
            if op == "lock_session":
                # A session may tighten the startup policy but cannot relax it.
                self.restricted = True
            elif op in ("backup", "write"):
                try:
                    include = data.get("includeDocument") is True
                    if op == "backup":
                        self.backup(include)
                    else:
                        self.write(
                            data["kind"],
                            include_document=include,
                            include_assignees=data.get("includeAssignees") is True,
                        )
                except Cancelled:
                    raise
                except Exception as exc:
                    return save_error(exc, op == "backup", self.ru)
            elif op != "view":
                view = None
                source = None
                if op in FILTERS:
                    candidate, source = self._read_with_source(op)
                elif op == "template":
                    candidate = corporate.start(data, self.ru)
                elif op == "procedure":
                    candidate = corporate.apply_procedure(self.workspace, data)
                elif op == "restore":
                    candidate, source = self._read_with_source("open", restored=True)
                elif op == "demo":
                    candidate = Workspace.pilot()
                elif op == "new":
                    candidate = Workspace.create(Project.model_validate(data))
                else:
                    if op == "currency" and "rate" in data:
                        data["rate"] = input_rate(data["rate"], self.ru)
                    candidate, view = self.workspace.change_for_display(
                        op, data, self.ru
                    )
                # A restored copy is unsaved until explicitly saved as a working file.
                dirty = op not in ("demo", "open") and not (
                    op == "template" and candidate.demo
                )
                result = self.response(candidate, dirty, view)
                self.workspace = candidate
                if op in ("new", "template", "demo", "import", "open", "restore"):
                    self.source = source
                self.dirty = dirty
                return result
            return self.response(self.workspace, self.dirty)
        except Cancelled:
            return '{"cancelled":true}'
        except ValidationError as exc:
            # Never include raw input or arbitrary exception messages in the UI.
            reasons = {
                "Month outside horizon": self.text(
                    "Choose a month within the plan.",
                    "Выберите месяц в пределах плана.",
                ),
                "Incomplete residual risk": self.text(
                    "Provide both residual ratings or leave both empty.",
                    "Укажите обе оценки после мер или оставьте обе пустыми.",
                ),
                "Duplicate ID": self.text(
                    "Risk ID already exists. Choose a unique ID.",
                    "Такой код риска уже есть. Укажите уникальный код.",
                ),
                "Projected volume exceeds one trillion. Reduce growth or horizon.": self.text(
                    "Projected volume exceeds one trillion. Reduce growth or horizon.",
                    "Прогноз продаж превышает триллион единиц. Уменьшите темп роста или срок планирования.",
                ),
                "Invalid amount format": self.text(
                    "Enter a number without thousands separators, e.g. 17000 or 17000.50.",
                    "Введите число без разделителей тысяч, например 17000 или 17000,50.",
                ),
                "Invalid project settings": self.text(
                    "Invalid project settings.", "Некорректные настройки проекта."
                ),
                "Use a rate of 1 for the same currency.": self.text(
                    "Use 1 for the same currency.",
                    "Для одинаковых валют укажите курс 1.",
                ),
                "Enter an exchange rate.": self.text(
                    "Enter an exchange rate.", "Укажите курс валюты."
                ),
            }
            details = []
            key = None
            for index, item in enumerate(exc.errors(include_input=False)[:5]):
                loc = item["loc"]
                field = loc[-1] if loc and item["type"] != "extra_forbidden" else None
                if not isinstance(field, str) or not (
                    field in FIELDS or field in EN or field in RU
                ):
                    field = None
                if index == 0:
                    key = field
                code = str(item.get("ctx", {}).get("error", ""))
                if (
                    code == "Month outside horizon"
                    and op == "project"
                    and self.workspace.actuals
                ):
                    last = max(self.workspace.actuals)
                    return json.dumps(
                        {
                            "field": "months",
                            "error": self.text(
                                f"Month {last} has actuals. Keep at least {last} months or review the entries in Plan vs actual.",
                                f"За {last}-й месяц уже есть данные. Укажите срок от {last} мес. или проверьте раздел «План и факт».",
                            ),
                        }
                    )
                reason = reasons.get(code, "")
                if item["type"] == "too_long" and loc == ("history",):
                    reason = self.text(
                        "Review history holds 50 checkpoints. Remove one before adding another.",
                        "В истории помещается 50 проверок. Удалите одну, чтобы добавить новую.",
                    )
                elif loc == ("rate",) and not reason:
                    reason = self.text(
                        "Use a rate above 0 and up to 1 billion with at most 12 decimal places.",
                        "Введите курс больше нуля и не выше 1 млрд, до 12 знаков после запятой.",
                    )
                label = translate(field, self.ru) if field else ""
                details.append(" · ".join(filter(None, [label, reason])))
            error = " · ".join(
                filter(
                    None,
                    [
                        self.text("Check input values", "Проверьте значения полей"),
                        *details,
                    ],
                )
            )
            return json.dumps({"error": error, "field": key})
        except Exception as exc:
            error = self.text(
                "Check the file, permissions, password or input limits.",
                "Проверьте файл, права доступа, пароль или допустимые значения.",
            )
            if isinstance(exc, FileSelectionError):
                error = self.text(
                    "Choose a regular file in approved storage. The selection changed or is not supported.",
                    "Файл изменился или выбран недопустимый путь. Укажите обычный файл в разрешённой папке.",
                )
            elif str(exc) == "Invalid procedure limit":
                error = self.text(
                    "Use percentages from 0 to 100 with up to two decimals.",
                    "Укажите проценты от 0 до 100, до двух знаков после запятой.",
                )
            elif str(exc).startswith("No readable text"):
                error = self.text(
                    "No readable text. Run OCR locally before importing a scan.",
                    "Нет читаемого текста. Сначала распознайте скан локально (OCR).",
                )
            elif isinstance(exc, ImportRejected):
                error = self.text(
                    "Import rejected. Check the file format and limits. Use a static copy without active content.",
                    "Импорт отклонён. Проверьте формат и ограничения. Используйте копию без активного содержимого.",
                )
            elif str(exc) == "Too many document findings":
                error = self.text(
                    "More than 1,000 document findings. Review a smaller section.",
                    "Более 1 000 замечаний к документу. Проверьте меньший фрагмент.",
                )
            if str(exc) == "Invalid exchange rate format":
                return json.dumps(
                    {
                        "field": "rate",
                        "error": self.text(
                            "Enter the rate without thousands separators. Use a decimal point, e.g. 1400.25.",
                            "Введите курс без разделителей тысяч, например 1400,25.",
                        ),
                    }
                )
            if str(exc) == "Risk currency locked":
                error = self.text(
                    "Clear risk costs and exposures first, or change the reporting currency.",
                    "Сначала удалите суммы в реестре рисков или смените валюту отчёта.",
                )
            if str(exc) == "Currency locked":
                error = self.text(
                    "Clear subscription assumptions, actuals and history before changing input currency. Use reporting currency for conversion.",
                    "Для смены валюты данных сначала удалите допущения подписок, факт и историю. Для пересчёта используйте валюту отчёта.",
                )
        return json.dumps({"error": error})


def document():
    """Load bundled assets in memory. All executable scripts use a per-run nonce."""
    channel = QFile(":/qtwebchannel/qwebchannel.js")
    if not channel.open(QIODevice.ReadOnly):
        raise RuntimeError("Qt WebChannel missing")
    assets = ROOT / "frontend"
    nonce = secrets.token_urlsafe(24)
    source = (assets / "index.html").read_text(encoding="utf-8")
    css = (assets / "style.css").read_text(encoding="utf-8")
    font = assets / "fonts" / "onest-variable.woff2"
    css = css.replace("__onest__", base64.b64encode(font.read_bytes()).decode("ascii"))
    scripts = "\n".join(
        (assets / name).read_text(encoding="utf-8")
        for name in (
            "app.js",
            "views.js",
            "preferences.js",
            "performance.js",
            "controls.js",
            "corporate.js",
            "chart.js",
            "interactions.js",
            "motion.js",
        )
    )
    return (
        source.replace("__NONCE__", nonce)
        .replace("__CSS__", css)
        .replace("__CHANNEL__", bytes(channel.readAll()).decode())
        .replace("__JS__", scripts)
    )


# Keep this stable across updates and identical to the Windows Start shortcut.
WINDOWS_APP_ID = "ProjectAuditor.Desktop"


def identify_process():
    """Group the actual application, not its Python host, in the Windows shell."""
    if sys.platform != "win32":
        return True
    import ctypes

    try:
        # Resolve the system copy only. Call before Qt can create any HWND.
        shell = ctypes.WinDLL("shell32.dll", winmode=0x800)
        set_id = shell.SetCurrentProcessExplicitAppUserModelID
        set_id.argtypes = [ctypes.c_wchar_p]
        set_id.restype = ctypes.c_long
        return set_id(WINDOWS_APP_ID) == 0
    except (AttributeError, OSError):
        # A restricted desktop must still be able to open local projects.
        return False


def configure_desktop(application):
    application.setApplicationDisplayName("Project Auditor")
    application.setDesktopFileName("project-auditor")
    # Keep Finder's padded ICNS in the Dock. Source runs use the local icon.
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        return
    icon = ROOT / "frontend/project-auditor"
    if sys.platform == "win32":
        native = QIcon(str(icon.with_suffix(".ico")))
        if native.availableSizes():
            application.setWindowIcon(native)
            return
    application.setWindowIcon(QIcon(str(icon.with_suffix(".png"))))


def restore_bounds(area):
    """Fit the unmaximized window on this monitor, in Qt logical pixels."""
    width = min(1380, area.width() * 9 // 10)
    height = min(900, area.height() * 5 // 6)
    # Center relative to the work area. Absolute centers round differently
    # on monitors to the left of, or above, the primary screen.
    x = area.x() + (area.width() - width) // 2
    y = area.y() + (area.height() - height) // 2
    return QRect(x, y, width, height)


def show_desktop(window):
    # Pick a monitor once. Do not fight the OS when dragging, snapping,
    # restoring or changing DPI. Wayland placement belongs to the compositor.
    if not QApplication.platformName().startswith("wayland"):
        screen = QApplication.screenAt(QCursor.pos()) or window.screen()
        if screen is not None:
            window.setScreen(screen)
            window.setGeometry(restore_bounds(screen.availableGeometry()))
    window.showMaximized()


class Window(QWebEngineView):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Project Auditor")
        self.setAttribute(Qt.WA_DeleteOnClose)
        # A 720p display at 200% can have less than 320 logical pixels
        # of usable height after the title bar and taskbar.
        self.setMinimumSize(320, 280)
        if sys.platform == "win32":
            self.setWindowIcon(QApplication.windowIcon())
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.setAcceptDrops(False)
        self.profile = QWebEngineProfile()
        self.guard = Offline(self.profile)
        self.profile.setUrlRequestInterceptor(self.guard)
        self.profile.setHttpCacheType(QWebEngineProfile.NoCache)
        self.profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies
        )
        self.profile.setPersistentPermissionsPolicy(
            QWebEngineProfile.PersistentPermissionsPolicy.AskEveryTime
        )
        self.profile.downloadRequested.connect(lambda download: download.cancel())
        self.browser = Page(self.profile, self)
        self.browser.permissionRequested.connect(lambda permission: permission.deny())
        self.setPage(self.browser)
        self.profile.setParent(self)
        self.browser.setBackgroundColor(QColor("#19191a"))
        self.settings().setUnknownUrlSchemePolicy(
            QWebEngineSettings.UnknownUrlSchemePolicy.DisallowUnknownUrlSchemes
        )
        for setting in (
            "WebGLEnabled",
            "ReadingFromCanvasEnabled",
            "BackForwardCacheEnabled",
            "AllowRunningInsecureContent",
            "AllowGeolocationOnInsecureOrigins",
            "AllowWindowActivationFromJavaScript",
            "NavigateOnDropEnabled",
            "PluginsEnabled",
            "PdfViewerEnabled",
            "AutoLoadIconsForPage",
            "LocalStorageEnabled",
            "LocalContentCanAccessRemoteUrls",
            "LocalContentCanAccessFileUrls",
            "JavascriptCanOpenWindows",
            "JavascriptCanAccessClipboard",
            "JavascriptCanPaste",
            "ScreenCaptureEnabled",
            "DnsPrefetchEnabled",
            "HyperlinkAuditingEnabled",
        ):
            self.settings().setAttribute(getattr(QWebEngineSettings, setting), False)
        self.bridge = Bridge(self)
        self._close_after_io = False
        self.bridge.loadFinished.connect(self._finish_close)
        self.channel = QWebChannel(self.browser)
        self.renderer_api = RendererAPI(self.bridge)
        self.channel.registerObject("audit", self.renderer_api)
        self.browser.setWebChannel(self.channel)
        self.setHtml(document(), QUrl("about:blank"))

    @Slot(str)
    def _finish_close(self, reply):
        if self._close_after_io:
            self._close_after_io = False
            # Keep the error visible even when the previous workspace was clean.
            if not json.loads(reply).get("error"):
                QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        if self.bridge.picking:
            event.ignore()
            return
        if self.bridge.loading is not None or self.bridge.saving is not None:
            # Imports can be cancelled. Encrypted writes finish before closing.
            self._close_after_io = True
            self.bridge.stop_load()
            event.ignore()
            return
        if self.bridge.confirm():
            super().closeEvent(event)
        else:
            event.ignore()


def check_startup(window, app):
    """Exit only after the WebChannel has rendered the offline sample."""

    if sys.platform != "darwin" and window.windowIcon().pixmap(16, 16).isNull():
        print("Project Auditor: missing desktop icon.", file=sys.stderr)
        QTimer.singleShot(0, lambda: app.exit(1))
        return

    def check():
        window.browser.runJavaScript(
            "!!document.querySelector('main h1') && state.demo === true && !busy",
            ready,
        )

    def ready(rendered):
        if rendered:
            if getattr(sys, "frozen", False):
                patch = qWebEngineChromiumSecurityPatchVersion()
                try:
                    current = tuple(map(int, patch.split(".")))
                except ValueError:
                    current = ()
                if current < (157, 0, 8103, 50):
                    print(
                        "Project Auditor: unsupported Chromium security patch level.",
                        file=sys.stderr,
                    )
                    app.exit(1)
                    return
                print(
                    f"Qt WebEngine {qWebEngineVersion()} (Chromium security {patch})."
                )
                # Exercise the installed parser via its private byte pipes.
                try:
                    demo = window.bridge.workspace
                    report = briefing(demo, True)
                    text = read_complex(".pdf", report).decode()
                    if "Сводка" not in "".join(text.split()):
                        raise ImportRejected
                except Exception:
                    print("Project Auditor: bundled PDF check failed.", file=sys.stderr)
                    app.exit(1)
                    return
            print("Project Auditor: sample loaded.")
            window.close()
        else:
            QTimer.singleShot(100, check)

    def timeout():
        print("Project Auditor: startup timed out.", file=sys.stderr)
        app.exit(1)

    QTimer.singleShot(30_000, timeout)
    QTimer.singleShot(0, check)


if __name__ == "__main__":
    identified = identify_process()
    app = QApplication([sys.argv[0]])
    configure_desktop(app)
    window = Window()
    show_desktop(window)
    if sys.argv[1:] == ["--smoke-test"]:
        if not identified:
            sys.exit("Project Auditor: Windows application identity unavailable.")
        check_startup(window, app)
    sys.exit(app.exec())

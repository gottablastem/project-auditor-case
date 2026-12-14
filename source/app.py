"""Offline desktop entry point. No socket server and no remote resources."""

import base64
import json
import os
import secrets
import sys
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from threading import Event

from pydantic import ValidationError

from project_auditor import corporate, vault
from project_auditor.currency import input_rate
from project_auditor.desktop_security import (
    FileSelectionError,
    choose_file,
    ciphertext_digest,
    configure_renderer,
    read_versioned,
    selected_file,
)
from project_auditor.document_review import extract
from project_auditor.files import MAX_FILE_BYTES, MAX_RECORD_BYTES, project
from project_auditor.import_worker import (
    FORMATS,
    ImportRejected,
    ImportStopped,
    read_complex,
)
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
    QRunnable,
    QSaveFile,
    QSettings,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QIcon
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

from project_auditor.briefing import BriefFontError, briefing, paint_brief, verify_brief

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


def response(workspace, dirty, ru, restricted, view=None):
    if view is None:
        view = workspace.analysis(ru)
    view["restricted"] = restricted
    view["presets"] = corporate.presets(ru)
    view["procedure"] = (
        workspace.procedure.model_dump() if workspace.procedure else None
    )
    # WebChannel carries a JSON string, not an inline script.
    return json.dumps(
        dict(view=view, dirty=dirty),
        default=str,
        ensure_ascii=False,
        separators=(",", ":"),
    )


def load_bytes(file, op, restricted):
    ext = file.suffix.lower()
    limit = vault.LIMIT if op == "open" else MAX_FILE_BYTES
    if op == "import" and ext in (".json", ".csv"):
        limit = MAX_RECORD_BYTES
    try:
        return read_versioned(file, limit, restricted)
    except FileSelectionError as exc:
        raise ImportRejected from exc


def imported_workspace(file, op, current, data, stop=None, ru=None):
    ext = file.suffix.lower()

    def parse():
        return read_complex(ext, data, stop=stop) if stop else read_complex(ext, data)

    if op == "import":
        if ext == ".xlsx":
            return Workspace.create(Project.model_validate_json(parse())), None
        if ext not in (".json", ".csv"):
            raise ImportRejected
        return Workspace.create(project(file.name, data)), None
    if ext not in (".pdf", ".docx", ".txt"):
        raise ImportRejected
    text = parse().decode() if ext in FORMATS else extract(file.name, data)
    document = {"name": "Document " + ext[1:].upper(), "text": text}
    if ru is None:
        return current.change("document", document), None
    return current.change_for_display("document", document, ru)


class LoadSignals(QObject):
    done = Signal(object, str)


@dataclass(frozen=True, slots=True, repr=False)
class ProjectSource:
    """A native-only revision of the active encrypted file, never a password or key."""

    path: Path
    version: tuple[int, int, int, int]
    digest: bytes
    restored: bool = False


class LoadWork(QRunnable):
    """One bounded import, with no GUI access, from selection through review."""

    def __init__(
        self,
        file,
        op,
        current,
        ru,
        restricted,
        encrypted=None,
        password=None,
        version=None,
    ):
        super().__init__()
        self.setAutoDelete(False)
        self.signals = LoadSignals()
        self.file, self.op, self.current = file, op, current
        self.ru, self.restricted = ru, restricted
        self.stop = Event()
        self.encrypted, self.password = encrypted, password
        self.version = version
        self.source = None

    def error(self, en, ru):
        return json.dumps({"error": ru if self.ru else en}, ensure_ascii=False)

    def run(self):
        candidate = None
        try:
            if self.stop.is_set():
                raise ImportStopped
            if self.encrypted is not None:
                candidate = vault.unseal(self.encrypted, self.password)
                self.source = ProjectSource(
                    self.file,
                    self.version,
                    sha256(self.encrypted).digest(),
                    restored=self.op == "restore",
                )
                view = None
            else:
                data, _ = load_bytes(self.file, self.op, self.restricted)
                if self.stop.is_set():
                    raise ImportStopped
                candidate, view = imported_workspace(
                    self.file, self.op, self.current, data, self.stop, self.ru
                )
            if self.stop.is_set():
                raise ImportStopped
            result = response(
                candidate, self.op != "open", self.ru, self.restricted, view
            )
        except ImportStopped:
            candidate = None
            result = '{"cancelled":true}'
        except Exception as exc:
            if self.encrypted is not None:
                result = self.error(
                    "Could not open the project. Check the password and file integrity.",
                    "Не удалось открыть проект. Проверьте пароль и целостность файла.",
                )
            elif isinstance(exc, ImportRejected) and str(exc).startswith(
                "No readable text"
            ):
                result = self.error(
                    "No readable text. Run OCR locally before importing a scan.",
                    "Нет читаемого текста. Сначала распознайте скан локально (OCR).",
                )
            elif str(exc) == "Too many document findings":
                result = self.error(
                    "More than 1,000 document findings. Review a smaller section.",
                    "Более 1 000 замечаний к документу. Проверьте меньший фрагмент.",
                )
            else:
                result = self.error(
                    "Import rejected. Check the file format and limits. Use a static copy without active content.",
                    "Импорт отклонён. Проверьте формат и ограничения. Используйте копию без активного содержимого.",
                )
            candidate = None
        finally:
            self.password = self.encrypted = None
        self.signals.done.emit(candidate, result)


class PartialOverwrite(Exception):
    """A filtered export must not replace the active project file."""


class RestoredBackupOverwrite(Exception):
    """Restoring loads a working copy, not permission to replace its backup."""


class ExportOverwrite(Exception):
    """The source is encrypted regardless of its original filename suffix."""


class ProjectChanged(Exception):
    """Another writer changed the active project since it was read or saved."""


def has_document(current):
    return bool(
        current.brief_text
        or current.brief_name
        or any(key.startswith("DOC-") for key in current.saved)
    )


def snapshot(current, include_document):
    if not include_document and has_document(current):
        return current.change("document", {"name": "", "text": ""})
    return current


def atomic_write(target, previous, payload, restricted, expected_digest=None):
    # A password prompt or report generation may take time. If the
    # destination changed while waiting, require a fresh selection.
    if selected_file(target, restricted) != previous:
        raise FileSelectionError
    file = QSaveFile(str(target))
    file.setDirectWriteFallback(False)
    if not file.open(QIODevice.WriteOnly):
        raise OSError
    try:
        if os.name == "posix" and not file.setPermissions(
            QFile.Permission.ReadOwner | QFile.Permission.WriteOwner
        ):
            raise OSError
        if file.write(payload) != len(payload):
            raise OSError
        # Coarse timestamps alone cannot distinguish same-size saves. Verify
        # the active file on the worker, then recheck its name just before commit.
        if (
            expected_digest is not None
            and ciphertext_digest(target, previous) != expected_digest
        ):
            raise ProjectChanged
        if selected_file(target, restricted) != previous or not file.commit():
            raise OSError
    except (OSError, FileSelectionError, ProjectChanged):
        file.cancelWriting()
        raise
    version = selected_file(target, restricted)
    if version is None or version[2] != len(payload):
        raise FileSelectionError
    return version


def write_snapshot(target, previous, payload, restricted, expected_digest):
    version = atomic_write(target, previous, payload, restricted, expected_digest)
    digest = sha256(payload).digest()
    # Do not accept another writer's revision as our own after the rename.
    if (
        ciphertext_digest(target, version) != digest
        or selected_file(target, restricted) != version
    ):
        raise ProjectChanged
    return ProjectSource(target, version, digest)


def save_error(exc, backup, ru):
    if isinstance(exc, PartialOverwrite):
        en, russian = (
            "The original is unchanged. Choose a new name for a copy without document text and tasks.",
            "Исходный файл не изменён. Сохраните копию без текста документа и задач под другим именем.",
        )
    elif isinstance(exc, RestoredBackupOverwrite):
        en, russian = (
            "Save the restored project under a new name to keep the backup.",
            "Сохраните восстановленный проект под другим именем, чтобы оставить резервную копию.",
        )
    elif isinstance(exc, ExportOverwrite):
        en, russian = (
            "An unencrypted export cannot replace the open project. Choose a new name.",
            "Нельзя заменить открытый проект незашифрованным файлом. Выберите другое имя.",
        )
    elif isinstance(exc, ProjectChanged):
        en, russian = (
            "The project file changed outside this window. Save your changes under a new name.",
            "Файл проекта изменился вне этого окна. Сохраните изменения под другим именем.",
        )
    elif isinstance(exc, BriefFontError):
        en, russian = (
            "Cannot render readable PDF text. Check system fonts or export HTML.",
            "Не удалось отобразить текст PDF. Проверьте системные шрифты или сохраните отчёт в HTML.",
        )
    elif str(exc) == "Password mismatch":
        en, russian = (
            "Enter the same nonblank password twice (12+ characters).",
            "Дважды введите один и тот же пароль от 12 символов, не только пробелы.",
        )
    elif str(exc) == "Restricted export":
        en, russian = (
            "Restricted mode: save an encrypted project instead.",
            "В ограниченном режиме доступно только зашифрованное сохранение.",
        )
    elif backup and isinstance(exc, FileExistsError):
        en, russian = (
            "Backups never overwrite a file. Choose a new name.",
            "Резервная копия не заменяет файл. Выберите новое имя.",
        )
    elif backup:
        en, russian = (
            "Backup not verified. Check storage and retry with a new filename.",
            "Копия не проверена. Проверьте папку и повторите с новым именем.",
        )
    else:
        en, russian = (
            "Could not save. Check the destination, file size and write permissions.",
            "Не удалось сохранить файл. Проверьте папку, размер файла и права на запись.",
        )
    return json.dumps({"error": russian if ru else en}, ensure_ascii=False)


class PdfPreparation(QRunnable):
    """Prepare data without touching Qt fonts, devices or widgets."""

    def __init__(self, workspace, ru):
        super().__init__()
        self.setAutoDelete(False)
        self.signals = LoadSignals()
        self.workspace, self.ru = workspace, ru

    def run(self):
        try:
            self.signals.done.emit(self.workspace.analysis(self.ru), "")
        except Exception as exc:
            self.signals.done.emit(None, save_error(exc, False, self.ru))


class SaveWork(QRunnable):
    """Keep passwords and filesystem operations in the native process."""

    def __init__(
        self,
        path,
        previous,
        workspace,
        password,
        backup,
        include,
        dirty,
        ru,
        restricted,
        kind,
        include_assignees,
        expected_digest,
    ):
        super().__init__()
        self.setAutoDelete(False)
        self.signals = LoadSignals()
        self.kind, self.include_assignees = kind, include_assignees
        self.pdf_payload = None
        self.saved_source = None
        self.expected_digest = expected_digest
        self.path, self.previous, self.workspace, self.password = (
            path,
            previous,
            workspace,
            password,
        )
        self.backup, self.include, self.dirty, self.ru, self.restricted = (
            backup,
            include,
            dirty,
            ru,
            restricted,
        )

    def run(self):
        dirty = None
        try:
            candidate = self.workspace
            if self.kind == "audit":
                candidate = snapshot(self.workspace, self.include)
                if self.backup:
                    vault.backup(self.path, candidate, self.password)
                else:
                    blob = vault.seal(candidate, self.password)
                    source = write_snapshot(
                        self.path,
                        self.previous,
                        blob,
                        self.restricted,
                        self.expected_digest,
                    )
                    if candidate is self.workspace:
                        self.saved_source = source
            elif self.kind == "pdf":
                payload = self.pdf_payload
                verify_brief(payload, self.ru, self.workspace.exchange.target)
                atomic_write(self.path, self.previous, payload, self.restricted)
            else:
                report = candidate.download(
                    self.kind, self.ru, include_assignees=self.include_assignees
                )
                atomic_write(self.path, self.previous, report, self.restricted)
            dirty = self.dirty
            if self.kind == "audit" and not self.backup and candidate is self.workspace:
                dirty = False
            result = json.dumps({"saved": True, "dirty": dirty})
        except Exception as exc:
            result = save_error(exc, self.backup, self.ru)
        finally:
            self.password = None
        self.signals.done.emit(dirty, result)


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

    def snapshot(self, include_document):
        return snapshot(self.workspace, include_document and not self.restricted)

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
        if not Path(filename).suffix:
            filename += ".audit"
        if not filename.lower().endswith(".audit"):
            raise ValueError("Wrong extension")
        if selected_file(Path(filename), self.restricted) is not None:
            raise FileExistsError
        return Path(filename)

    def backup(self, include_document):
        target = self.pick_backup()
        vault.backup(target, self.snapshot(include_document), self.password(True))

    def pick_output(self, kind, include_document=False):
        if kind not in ("audit", "xlsx", "csv", "jira", "json", "html", "pdf"):
            raise ValueError
        if self.restricted and kind != "audit":
            raise ValueError("Restricted export")
        ext = "csv" if kind == "jira" else kind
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
            name + "." + ext,
            f"{ext.upper()} (*.{ext})",
            "",
            QFileDialog.Option.DontResolveSymlinks,
        )
        if not filename:
            raise Cancelled
        added_suffix = not Path(filename).suffix
        if added_suffix:
            filename += "." + ext
        if not filename.lower().endswith("." + ext):
            raise ValueError("Wrong extension")
        target = Path(filename)
        previous = selected_file(target, self.restricted)
        if added_suffix and previous is not None:
            raise FileSelectionError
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

    def write(self, kind, *, include_document=False, include_assignees=False):
        target, previous, expected_digest = self.pick_output(kind, include_document)
        workspace = (
            self.snapshot(include_document) if kind == "audit" else self.workspace
        )
        payload = (
            vault.seal(workspace, self.password(True))
            if kind == "audit"
            else briefing(self.workspace, self.ru)
            if kind == "pdf"
            else workspace.download(kind, self.ru, include_assignees=include_assignees)
        )
        if kind != "audit":
            atomic_write(target, previous, payload, self.restricted)
            return
        source = write_snapshot(
            target, previous, payload, self.restricted, expected_digest
        )
        if workspace is self.workspace:
            self.source = source
            self.dirty = False

    @Slot(str, bool, bool, bool, bool, result=str)
    def begin_save(self, kind, backup, include_document, include_assignees, ru):
        if self.picking or self.loading is not None or self.saving is not None:
            return self.io_busy()
        self.ru = ru
        if backup:
            kind = "audit"
        if kind not in ("audit", "xlsx", "csv", "jira", "json", "html", "pdf"):
            return '{"cancelled":true}'
        self.picking = True
        try:
            target, previous, expected_digest = (
                (self.pick_backup(), None, None)
                if backup
                else self.pick_output(kind, include_document)
            )
            password = self.password(True) if kind == "audit" else None
        except Cancelled:
            return '{"cancelled":true}'
        except Exception as exc:
            return save_error(exc, backup, ru)
        finally:
            self.picking = False
        work = SaveWork(
            target,
            previous,
            self.workspace,
            password,
            backup,
            include_document and not self.restricted,
            self.dirty,
            ru,
            self.restricted,
            kind,
            include_assignees,
            expected_digest,
        )
        self.saving = work
        work.signals.done.connect(self.finish_save, Qt.ConnectionType.QueuedConnection)
        if kind == "pdf":
            preparation = PdfPreparation(work.workspace, ru)
            self.pdf_preparation = preparation
            preparation.signals.done.connect(
                self.paint_prepared_pdf, Qt.ConnectionType.QueuedConnection
            )
            self.pool.start(preparation)
        else:
            self.pool.start(work)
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
        except Exception as exc:
            self.finish_save(None, save_error(exc, False, work.ru))
            return
        self.pool.start(work)

    @Slot(object, str)
    def finish_save(self, dirty, result):
        if self.saving is None:
            return
        if self.saving.saved_source is not None:
            self.source = self.saving.saved_source
        self.saving = None
        if dirty is not None:
            self.dirty = dirty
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
            elif op == "backup":
                try:
                    self.backup(data.get("includeDocument") is True)
                except FileExistsError:
                    return json.dumps(
                        {
                            "error": self.text(
                                "Backups never overwrite a file. Choose a new name.",
                                "Резервная копия не заменяет файл. Выберите новое имя.",
                            )
                        }
                    )
                except OSError:
                    return json.dumps(
                        {
                            "error": self.text(
                                "Backup not verified. Check storage and retry with a new filename.",
                                "Копия не проверена. Проверьте папку и повторите с новым именем.",
                            )
                        }
                    )
            elif op == "write":
                try:
                    self.write(
                        data["kind"],
                        include_document=data.get("includeDocument") is True,
                        include_assignees=data.get("includeAssignees") is True,
                    )
                except BriefFontError:
                    return json.dumps(
                        {
                            "error": self.text(
                                "Cannot render readable PDF text. Check system fonts or export HTML.",
                                "Не удалось отобразить текст PDF. Проверьте системные шрифты или сохраните отчёт в HTML.",
                            )
                        }
                    )
                except OSError:
                    return json.dumps(
                        {
                            "error": self.text(
                                "Could not save. Close the file in other apps or choose a writable folder.",
                                "Не удалось сохранить файл. Закройте его в других приложениях или выберите папку с правом записи.",
                            )
                        }
                    )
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
        except (
            PartialOverwrite,
            ProjectChanged,
            ExportOverwrite,
            RestoredBackupOverwrite,
        ) as exc:
            return save_error(exc, False, self.ru)
        except ValidationError as exc:
            # Never include raw input or arbitrary exception messages in the UI.
            reasons = {
                "Month outside horizon": self.text(
                    "Remove reported months outside the new horizon first.",
                    "Сначала удалите фактические данные за пределами нового срока.",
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
                reason = reasons.get(str(item.get("ctx", {}).get("error", "")), "")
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
            elif str(exc) == "Password mismatch":
                error = self.text(
                    "Enter the same nonblank password twice, at least 12 characters.",
                    "Дважды введите один и тот же непустой пароль длиной от 12 символов.",
                )
            elif str(exc) == "Invalid procedure limit":
                error = self.text(
                    "Use percentages from 0 to 100 with up to two decimals.",
                    "Укажите проценты от 0 до 100, до двух знаков после запятой.",
                )
            elif str(exc) == "Restricted export":
                error = self.text(
                    "Restricted mode: save an encrypted project instead.",
                    "В ограниченном режиме доступно только зашифрованное сохранение.",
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


def configure_desktop(application):
    application.setDesktopFileName("project-auditor")
    # Keep Finder's padded ICNS in the Dock. All other launches use the
    # local PNG, including source runs without an application bundle.
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        return
    application.setWindowIcon(QIcon(str(ROOT / "frontend/project-auditor.png")))


class Window(QWebEngineView):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Project Auditor")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(1380, 900)
        self.setMinimumSize(320, 500)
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
    app = QApplication([sys.argv[0]])
    configure_desktop(app)
    window = Window()
    window.show()
    if sys.argv[1:] == ["--smoke-test"]:
        check_startup(window, app)
    sys.exit(app.exec())

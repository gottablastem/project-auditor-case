"""Read and validate local files; never give paths or parser errors to the page."""

import json
import logging
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from threading import Event

from cryptography.exceptions import InvalidTag
from pydantic import ValidationError

from . import corporate, vault
from .desktop_security import FileSelectionError, read_versioned
from .document_review import extract
from .files import MAX_FILE_BYTES, MAX_RECORD_BYTES, project
from .import_worker import FORMATS, ImportRejected, ImportStopped, read_complex
from .models import Project
from .workspace import Workspace

# isort: split
from PySide6.QtCore import QObject, QRunnable, Signal

_LOG = logging.getLogger(__name__)


def record_load_failure(exc):
    # Only emit fixed type names. Third-party exception names, text, tracebacks
    # and chained errors can all carry document or user data.
    for category in (
        ImportRejected,
        InvalidTag,
        ValidationError,
        FileNotFoundError,
        PermissionError,
        OSError,
        UnicodeError,
        ValueError,
        TypeError,
        RuntimeError,
    ):
        if isinstance(exc, category):
            _LOG.warning("LoadWork failed: %s", category.__name__)
            return
    _LOG.warning("LoadWork failed: Exception")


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


class WorkSignals(QObject):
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
        self.signals = WorkSignals()
        self.file, self.op = file, op
        self.current = current if op == "brief" else None
        self.ru, self.restricted = ru, restricted
        self.stop = Event()
        self.encrypted, self.password = encrypted, password
        self.version = version
        self.source = None

    def error(self, en, ru):
        return json.dumps({"error": ru if self.ru else en}, ensure_ascii=False)

    def clear_inputs(self):
        self.current = self.password = self.encrypted = self.file = None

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
            record_load_failure(exc)
            if self.encrypted is not None:
                result = self.error(
                    "Could not open the project. Check the password and file integrity.",
                    "Не удалось открыть проект. Проверьте пароль и целостность файла.",
                )
            elif (
                isinstance(exc, ImportRejected)
                and exc.args
                and isinstance(exc.args[0], str)
                and exc.args[0].startswith("No readable text")
            ):
                result = self.error(
                    "No readable text. Run OCR locally before importing a scan.",
                    "Нет читаемого текста. Сначала распознайте скан локально (OCR).",
                )
            elif exc.args == ("Too many document findings",):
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
            self.clear_inputs()
            if candidate is None:
                self.source = None
        self.signals.done.emit(candidate, result)

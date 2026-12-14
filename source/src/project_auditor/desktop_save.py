"""Desktop output formats, non-destructive saves and optional worker execution."""

import json
import os
from hashlib import sha256
from pathlib import Path

from PySide6.QtCore import QFile, QIODevice, QRunnable, QSaveFile

from . import vault
from .briefing import BriefFontError, verify_brief
from .desktop_load import ProjectSource, WorkSignals
from .desktop_security import FileSelectionError, ciphertext_digest, selected_file

# Jira tasks use the CSV writer and must have a .csv filename.
EXTENSIONS = {
    "audit": ".audit",
    "json": ".json",
    "xlsx": ".xlsx",
    "csv": ".csv",
    "jira": ".csv",
    "html": ".html",
    "pdf": ".pdf",
}
# Recognise wrong explicit file formats, not arbitrary dots in a name or date.
_KNOWN_SUFFIXES = frozenset(EXTENSIONS.values()) | {
    ".doc",
    ".docx",
    ".txt",
    ".htm",
    ".xls",
    ".xlsm",
}


class FormatMismatch(ValueError):
    def __init__(self, kind):
        self.extension = EXTENSIONS[kind]


class DestinationExists(FileSelectionError):
    """The picker did not confirm replacement of an automatically completed name."""


def output_path(filename, kind):
    """Preserve dotted stems and explicit suffix casing; never swap a file type."""
    path = Path(filename)
    extension = EXTENSIONS[kind]
    name = path.name.rstrip(".")
    if not name.strip():
        raise FileSelectionError
    if name.casefold().endswith(extension):
        return path.with_name(name)
    if Path(name).suffix.casefold() in _KNOWN_SUFFIXES:
        raise FormatMismatch(kind)
    return path.with_name(name + extension)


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
    if isinstance(exc, FormatMismatch):
        en, russian = (
            f"Use {exc.extension} for this format, or enter the name without an extension.",
            f"Для этого формата укажите расширение {exc.extension} или введите имя без расширения.",
        )
    elif isinstance(exc, DestinationExists):
        en, russian = (
            "A file with the added extension exists. Choose a new name or select the full filename to confirm replacement.",
            "Файл с добавленным расширением уже существует. Выберите другое имя или укажите полное имя для подтверждения замены.",
        )
    elif isinstance(exc, FileSelectionError):
        en, russian = (
            "Choose a regular file in approved storage. The selection changed or is not supported.",
            "Файл изменился или выбран недопустимый путь. Укажите обычный файл в разрешённой папке.",
        )
    elif isinstance(exc, PartialOverwrite):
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
    elif isinstance(exc, OSError):
        en, russian = (
            "Could not save. Close the file in other apps or choose a writable folder.",
            "Не удалось сохранить файл. Закройте его в других приложениях или выберите папку с правом записи.",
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
        self.signals = WorkSignals()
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
        self.signals = WorkSignals()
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

    def execute(self):
        """One commit path for native calls and worker jobs; errors propagate."""
        try:
            if self.kind == "audit":
                candidate = snapshot(
                    self.workspace, self.include and not self.restricted
                )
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
                        return False
            else:
                if self.restricted:
                    raise ValueError("Restricted export")
                if self.kind == "pdf":
                    payload = self.pdf_payload
                    verify_brief(payload, self.ru, self.workspace.exchange.target)
                else:
                    payload = self.workspace.download(
                        self.kind, self.ru, include_assignees=self.include_assignees
                    )
                atomic_write(self.path, self.previous, payload, self.restricted)
            return self.dirty
        finally:
            self.password = None

    def run(self):
        try:
            dirty = self.execute()
            result = json.dumps({"saved": True, "dirty": dirty})
        except Exception as exc:
            dirty = None
            result = save_error(exc, self.backup, self.ru)
        self.signals.done.emit(dirty, result)

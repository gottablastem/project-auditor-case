"""Small checks at desktop boundaries. These do not replace managed storage ACLs."""

import os
import stat
import sys
from contextlib import contextmanager
from hashlib import sha256


def configure_renderer(env):
    # Keep the one display workaround used in the test and packaging jobs, but
    # never pass free-form browser arguments or debugging overrides to Qt.
    env.pop("QTWEBENGINE_REMOTE_DEBUGGING", None)
    env.pop("QTWEBENGINE_DISABLE_SANDBOX", None)
    flags = env.pop("QTWEBENGINE_CHROMIUM_FLAGS", "").split()
    if "--disable-gpu" in flags:
        env["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu"


def choose_file(picker, *args):
    """Run a modal picker without writing shared Qt dialog history on Linux."""
    if sys.platform != "linux":
        # NativeFormat ignores setPath on Windows and macOS.
        return picker(*args)

    from PySide6.QtCore import QSettings

    # QFileDialog writes QtProject/FileDialog even on cancel. Keep its writes
    # inside a read-only Qt resource namespace for this call. setPath affects
    # new settings instances in this process only, not the existing prefs store.
    fmt, scope = QSettings.Format.NativeFormat, QSettings.Scope.UserScope
    original = os.path.dirname(QSettings(scope, "Project Auditor").fileName())
    QSettings.setPath(fmt, scope, ":/project-auditor/picker")
    try:
        return picker(*args)
    finally:
        QSettings.setPath(fmt, scope, original)


class FileSelectionError(ValueError):
    """Do not show the selected path or platform exception in the renderer."""


def _version(info):
    if not stat.S_ISREG(info.st_mode):
        raise FileSelectionError
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def selected_file(path, restricted):
    """Identify the final entry without following a symbolic link."""
    if restricted and os.fspath(path).startswith(("//", "\\\\")):
        raise FileSelectionError
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    return _version(info)


@contextmanager
def _checked_reader(path, version):
    """Check the selected regular file on its actual descriptor, before and after I/O."""

    def open_regular(name, flags):
        # Use the actual descriptor for validation. Avoid blocking on a FIFO
        # and refuse a last-component link where the OS supports these flags.
        return os.open(
            name, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        )

    with open(path, "rb", opener=open_regular) as stream:
        if _version(os.fstat(stream.fileno())) != version:
            raise FileSelectionError
        yield stream
        if _version(os.fstat(stream.fileno())) != version:
            raise FileSelectionError


def read_versioned(path, limit, restricted):
    """Read the selected file and retain the revision verified on its descriptor."""
    version = selected_file(path, restricted)
    if not version or version[2] > limit:
        raise FileSelectionError
    with _checked_reader(path, version) as stream:
        data = stream.read(version[2] + 1)
        if len(data) != version[2]:
            raise FileSelectionError
    return data, version


def ciphertext_digest(path, version):
    """Hash a bounded, previously validated snapshot without a second full copy."""
    digest = sha256()
    remaining = version[2]
    with _checked_reader(path, version) as stream:
        while remaining:
            block = stream.read(min(128 * 1024, remaining))
            if not block:
                raise FileSelectionError
            digest.update(block)
            remaining -= len(block)
    return digest.digest()

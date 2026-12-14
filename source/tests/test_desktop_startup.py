"""Desktop shell regressions. Real Explorer integration needs a Windows runner."""

import ctypes
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import app


def test_process_uses_a_stable_windows_id_and_handles_restricted_shell(monkeypatch):
    shell = Mock()
    load = Mock(return_value=shell)
    monkeypatch.setattr(ctypes, "WinDLL", load, raising=False)
    monkeypatch.setattr(app, "sys", SimpleNamespace(platform="linux"))
    assert app.identify_process()
    load.assert_not_called()
    monkeypatch.setattr(app, "sys", SimpleNamespace(platform="win32"))
    setter = shell.SetCurrentProcessExplicitAppUserModelID
    setter.return_value = 0
    assert app.identify_process()
    setter.assert_called_once_with("ProjectAuditor.Desktop")
    setter.return_value = -1
    assert not app.identify_process()
    load.side_effect = OSError
    assert not app.identify_process()


@pytest.mark.parametrize(
    "area",
    [
        app.QRect(-1920, 0, 1920, 1000),
        app.QRect(2500, -710, 1280, 680),
        app.QRect(0, 48, 911, 469),
        app.QRect(0, 0, 640, 323),
    ],
)
def test_restore_rectangle_stays_in_the_monitor_work_area(area):
    bounds = app.restore_bounds(area)
    left, top = bounds.x() - area.x(), bounds.y() - area.y()
    assert abs(left - (area.right() - bounds.right())) <= 1
    assert abs(top - (area.bottom() - bounds.bottom())) <= 1
    assert area.contains(bounds) and bounds != area


def test_qt_maximize_restore_and_native_icon_sizes(tmp_path):
    # Isolate application-wide settings and the mock display from other Qt tests.
    code = """
import sys
from pathlib import Path
from types import SimpleNamespace
root = Path(sys.argv[1])
sys.path[:0] = [str(root), str(root / "src")]
import app
from PySide6.QtWidgets import QWidget

qt = app.QApplication([])
app.sys = SimpleNamespace(platform="win32")
app.configure_desktop(qt)
icon = qt.windowIcon()
sizes = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
assert sorted(v.width() for v in icon.availableSizes()) == sizes
assert all(not icon.pixmap(n, n).isNull() for n in sizes)

w = QWidget()
app.show_desktop(w)
qt.processEvents()
assert w.isMaximized() and not w.isFullScreen()
assert w.frameGeometry() == w.screen().availableGeometry()
assert w.windowIcon().cacheKey() == icon.cacheKey()
assert app.QInputDialog(w).windowIcon().cacheKey() == icon.cacheKey()
w.showNormal()
w.resize(540, 360)
qt.processEvents()
w.showMaximized()
w.showNormal()
qt.processEvents()
assert not w.isMaximized() and (w.width(), w.height()) == (540, 360)
w.close()
"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR="1")
    subprocess.run(
        [sys.executable, "-B", "-c", code, str(app.ROOT)],
        env=env,
        cwd=tmp_path,
        check=True,
        timeout=30,
    )

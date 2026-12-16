"""Benign fixtures and platform API contracts for the dedicated file parser."""

import ctypes
import subprocess
import sys
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from docx import Document

from project_auditor import document_review as review
from project_auditor import import_worker as worker


def test_docx_preserves_paragraphs_and_cells_and_counts_separators(monkeypatch):
    doc = Document()
    doc.add_paragraph("Смета")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "А"
    table.cell(0, 1).text = "Б"
    doc.add_paragraph("")
    stream = BytesIO()
    doc.save(stream)
    expected = "Смета\n\nА\nБ"
    assert worker.read_complex(".docx", stream.getvalue()).decode() == expected
    monkeypatch.setattr(review, "MAX_DOCUMENT_CHARS", len(expected))
    assert review.extract("test.docx", stream.getvalue()) == expected
    monkeypatch.setattr(review, "MAX_DOCUMENT_CHARS", len(expected) - 1)
    with pytest.raises(ValueError, match="500,000"):
        review.extract("test.docx", stream.getvalue())


def test_pdf_stops_extraction_before_later_pages(monkeypatch):
    pages = [Mock() for _ in range(4)]
    for page, text in zip(pages, ("Page", None, "Two", "Next"), strict=True):
        page.extract_text.return_value = text
    monkeypatch.setattr("pypdf.PdfReader", lambda stream: SimpleNamespace(pages=pages))
    monkeypatch.setattr(review, "MAX_DOCUMENT_CHARS", len("Page\n\nTwo") - 1)
    with pytest.raises(ValueError, match="500,000"):
        review.extract("sample.pdf", b"%PDF-1.7")
    pages[2].extract_text.assert_called_once()
    pages[3].extract_text.assert_not_called()


@pytest.mark.parametrize("mode", ["linux", "darwin"])
def test_posix_limits_respect_stricter_parent(monkeypatch, mode):
    fake = SimpleNamespace(
        RLIMIT_CPU=0,
        RLIMIT_AS=1,
        RLIMIT_CORE=2,
        RLIM_INFINITY=-1,
        getrlimit=lambda k: (4, -1) if k == 0 else (-1, -1),
        setrlimit=Mock(),
    )
    monkeypatch.setitem(sys.modules, "resource", fake)
    monkeypatch.setattr(sys, "platform", mode)
    worker._limit_resources()
    calls = dict(call.args for call in fake.setrlimit.call_args_list)
    assert calls[0] == (4, 4)
    assert calls[2] == (0, 0)
    if mode == "linux":
        assert calls[1] == (worker.MAX_MEMORY, worker.MAX_MEMORY)
    else:
        assert 1 not in calls


@pytest.mark.parametrize("failure", [None, "create", "set", "assign"])
def test_windows_parser_installs_its_own_job_before_input(monkeypatch, failure):
    kernel = Mock()
    kernel.CreateJobObjectW.return_value = None if failure == "create" else 45
    kernel.SetInformationJobObject.return_value = failure != "set"
    kernel.GetCurrentProcess.return_value = 67
    kernel.AssignProcessToJobObject.return_value = failure != "assign"
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: kernel, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    if failure:
        stdin = Mock()
        monkeypatch.setattr(sys, "stdin", stdin)
        with pytest.raises(worker.ImportRejected):
            worker._parse(".pdf")
        stdin.buffer.read.assert_not_called()
    else:
        worker._limit_resources()
    if failure == "create":
        kernel.CloseHandle.assert_not_called()
        return
    kernel.CloseHandle.assert_called_once_with(45)
    job, kind, ptr, size = kernel.SetInformationJobObject.call_args.args
    assert (job, kind, size) == (45, 9, 144)
    info = ptr._obj
    assert type(info).process_memory.offset == 112
    assert info.basic.flags == 0x102
    assert info.basic.process_time == 100_000_000
    assert info.process_memory == 768 * 1024**2
    if failure == "set":
        kernel.AssignProcessToJobObject.assert_not_called()
    else:
        kernel.AssignProcessToJobObject.assert_called_once_with(45, 67)


def test_darwin_reads_process_footprint_and_rss(monkeypatch):
    def answer(pid, flavor, ptr):
        usage = ptr._obj
        assert (pid, flavor, ctypes.sizeof(usage)) == (17, 0, 96)
        assert type(usage).resident_size.offset == 64
        assert type(usage).phys_footprint.offset == 72
        usage.resident_size, usage.phys_footprint = 82, 91
        return 0

    lib = Mock()
    lib.proc_pid_rusage.side_effect = answer
    monkeypatch.setattr(ctypes, "CDLL", lambda path: lib)
    read = worker._mac_memory_reader()
    assert read(17) == 91
    lib.proc_pid_rusage.side_effect = None
    lib.proc_pid_rusage.return_value = -1
    assert read(17) is None


@pytest.mark.parametrize("state", ["quick", "over", "missing", "finished"])
def test_darwin_monitor_reaps_and_handles_exits(monkeypatch, state):
    child = MagicMock()
    child.__enter__.return_value = child
    child.pid = 17
    child.returncode = 0
    child.poll.return_value = None
    samples = [1, worker.MAX_MEMORY + 1 if state == "over" else None]

    def read(pid):
        assert pid == child.pid
        value = samples.pop(0)
        if value is None and state == "finished":
            child.poll.return_value = 0
        return value

    def communicate(input=None, timeout=None):
        if timeout is None:
            return b"", None
        if input and state != "quick":
            raise subprocess.TimeoutExpired("parser", timeout)
        child.poll.return_value = 0
        return b"ok", None

    child.communicate.side_effect = communicate
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: child)
    monkeypatch.setattr(worker, "_mac_memory_reader", lambda: read)
    if state in ("quick", "finished"):
        assert worker.read_complex(".pdf", b"sample") == b"ok"
        child.kill.assert_not_called()
    else:
        with pytest.raises(worker.ImportRejected):
            worker.read_complex(".pdf", b"sample")
        child.kill.assert_called_once_with()
        assert child.communicate.call_args.args == ()
        assert child.communicate.call_args.kwargs == {}

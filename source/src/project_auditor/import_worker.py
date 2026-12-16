"""Desktop parser boundary. Only bytes and a fixed format code cross the pipe."""

import os
import subprocess
import sys
from pathlib import Path
from threading import Event
from time import monotonic

FORMATS = {".xlsx", ".docx", ".pdf"}
TIMEOUT = 15
NO_TEXT = 20
MAX_RESULT_BYTES = 2_000_000
MAX_MEMORY = 768 * 1024**2
CPU_SECONDS = 10


class ImportRejected(ValueError):
    pass


class ImportStopped(Exception):
    pass


def _command(ext):
    if getattr(sys, "frozen", False):
        name = "AuditorParser.exe" if os.name == "nt" else "AuditorParser"
        return [str(Path(sys.executable).with_name(name)), ext]
    return [sys.executable, "-I", "-B", str(Path(__file__).resolve()), ext]


def _checked_output(data):
    if not 0 < len(data) <= MAX_RESULT_BYTES:
        raise ImportRejected
    return data


def read_complex(ext, data, *, stop=None):
    from .files import MAX_FILE_BYTES

    if ext not in FORMATS or not 0 < len(data) <= MAX_FILE_BYTES:
        raise ImportRejected
    # Pass no project path, Python environment overrides or application tokens.
    # Interpreter, runtime and private temporary directory paths can identify the user.
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper()
        in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"}
    }
    env["OPENBLAS_NUM_THREADS"] = "1"
    args = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.DEVNULL,
        "env": env,
        "cwd": Path(__file__).resolve().parent,
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
    }
    try:
        result = _cancellable(
            _command(ext), data, stop if stop is not None else Event(), args
        )
    except (OSError, subprocess.TimeoutExpired):
        # The command, paths and partial output are private. Raise outside
        # the handler so neither __cause__ nor __context__ carries them.
        result = None
    if result is None:
        raise ImportRejected
    if result.returncode == NO_TEXT:
        raise ImportRejected("No readable text")
    if result.returncode:
        raise ImportRejected
    return _checked_output(result.stdout)


def _cancellable(command, data, stop, args):
    deadline = monotonic() + TIMEOUT
    if stop.is_set():
        raise ImportStopped
    memory_used = _mac_memory_reader() if sys.platform == "darwin" else None
    with subprocess.Popen(command, stdin=subprocess.PIPE, **args) as child:
        send = data
        try:
            while not stop.is_set() and (remaining := deadline - monotonic()) > 0:
                if memory_used is not None and child.poll() is None:
                    used = memory_used(child.pid)
                    # A process can exit between poll() and proc_pid_rusage().
                    if used is None:
                        if child.poll() is None:
                            raise ImportRejected
                    elif used > MAX_MEMORY:
                        raise ImportRejected
                try:
                    output, _ = child.communicate(
                        input=send, timeout=min(remaining, 0.1)
                    )
                    return subprocess.CompletedProcess(
                        command, child.returncode, output
                    )
                except subprocess.TimeoutExpired:
                    # communicate retains the prior input and output buffers on retry.
                    send = None
            if stop.is_set():
                raise ImportStopped
            raise subprocess.TimeoutExpired(command, TIMEOUT)
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()


def _mac_memory_reader():
    """Monitor the worker outside its interpreter; Darwin RLIMIT_AS isn't a hard cap.

    Sampling only bounds sustained use. A single allocation can exceed the
    budget between communicate() timeouts. Never inspect other processes.
    """
    import ctypes as c

    class Usage(c.Structure):
        # Darwin sys/resource.h, rusage_info_v0.
        _fields_ = [
            ("uuid", c.c_uint8 * 16),
            ("times_wakeups_pageins_wired", c.c_uint64 * 6),
            ("resident_size", c.c_uint64),
            ("phys_footprint", c.c_uint64),
            ("start_exit", c.c_uint64 * 2),
        ]

    try:
        query = c.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage
    except AttributeError:
        raise ImportRejected from None
    query.argtypes = [c.c_int, c.c_int, c.POINTER(Usage)]
    query.restype = c.c_int

    def read(pid):
        usage = Usage()
        if query(pid, 0, c.byref(usage)) != 0:  # RUSAGE_INFO_V0
            return None
        return max(usage.resident_size, usage.phys_footprint)

    return read


def _windows_job():
    """Apply a private commit and user-mode CPU budget to this parser only."""
    import ctypes as c

    class Basic(c.Structure):
        # JOBOBJECT_BASIC_LIMIT_INFORMATION, winnt.h
        _fields_ = [
            ("process_time", c.c_int64),
            ("job_time", c.c_int64),
            ("flags", c.c_uint32),
            ("min_working_set", c.c_size_t),
            ("max_working_set", c.c_size_t),
            ("max_processes", c.c_uint32),
            ("affinity", c.c_size_t),
            ("priority", c.c_uint32),
            ("scheduling", c.c_uint32),
        ]

    class Extended(c.Structure):
        _fields_ = [
            ("basic", Basic),
            ("io_counters", c.c_uint64 * 6),
            ("process_memory", c.c_size_t),
            ("job_memory", c.c_size_t),
            ("peak_process_memory", c.c_size_t),
            ("peak_job_memory", c.c_size_t),
        ]

    kernel = c.WinDLL("kernel32", use_last_error=True)
    handle = c.c_void_p
    kernel.CreateJobObjectW.argtypes = [handle, c.c_wchar_p]
    kernel.CreateJobObjectW.restype = handle
    kernel.GetCurrentProcess.argtypes = []
    kernel.GetCurrentProcess.restype = handle
    kernel.SetInformationJobObject.argtypes = [
        handle,
        c.c_int,
        c.POINTER(Extended),
        c.c_uint32,
    ]
    kernel.SetInformationJobObject.restype = c.c_int
    kernel.AssignProcessToJobObject.argtypes = [handle, handle]
    kernel.AssignProcessToJobObject.restype = c.c_int
    kernel.CloseHandle.argtypes = [handle]
    kernel.CloseHandle.restype = c.c_int

    limits = Extended()
    limits.basic.flags = 0x0002 | 0x0100  # PROCESS_TIME | PROCESS_MEMORY
    limits.basic.process_time = CPU_SECONDS * 10_000_000  # 100 ns units
    limits.process_memory = MAX_MEMORY
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ImportRejected
    try:
        # JobObjectExtendedLimitInformation = 9. Never parse unconstrained
        # if a parent job's policy forbids assigning a nested job.
        if not kernel.SetInformationJobObject(
            job, 9, c.byref(limits), c.sizeof(limits)
        ):
            raise ImportRejected
        if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
            raise ImportRejected
    finally:
        # Without KILL_ON_JOB_CLOSE, membership keeps the limits until exit.
        kernel.CloseHandle(job)


def _limit_resources():
    if sys.platform == "win32":
        _windows_job()
    elif sys.platform in ("linux", "darwin"):
        import resource

        budgets = [(resource.RLIMIT_CPU, CPU_SECONDS), (resource.RLIMIT_CORE, 0)]
        if sys.platform == "linux":
            budgets.append((resource.RLIMIT_AS, MAX_MEMORY))
        for kind, cap in budgets:
            # Never raise a stricter inherited soft limit.
            for inherited in resource.getrlimit(kind):
                if inherited != resource.RLIM_INFINITY:
                    cap = min(cap, inherited)
            resource.setrlimit(kind, (cap, cap))


def _parse(ext):
    _limit_resources()
    # Resolve this exact install, even in an editable source checkout.
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from project_auditor.document_review import extract
    from project_auditor.files import MAX_FILE_BYTES, project

    if ext not in FORMATS:
        raise ImportRejected
    data = sys.stdin.buffer.read(MAX_FILE_BYTES + 1)
    if ext == ".xlsx":
        return project("input.xlsx", data).model_dump_json().encode()
    return extract("input" + ext, data).encode()


if __name__ == "__main__":
    try:
        sys.stdout.buffer.write(_checked_output(_parse(sys.argv[1])))
    except Exception as exc:
        # No traceback, private path or document text on either output stream.
        sys.exit(NO_TEXT if str(exc).startswith("No readable text.") else 1)

"""Desktop parser boundary. Only bytes and a fixed format code cross the pipe."""

import os
import subprocess
import sys
from pathlib import Path
from time import monotonic

FORMATS = {".xlsx", ".docx", ".pdf"}
TIMEOUT = 15
NO_TEXT = 20
MAX_RESULT_BYTES = 2_000_000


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
        if stop is None:
            result = subprocess.run(_command(ext), input=data, timeout=TIMEOUT, **args)
        else:
            result = _cancellable(_command(ext), data, stop, args)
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
    with subprocess.Popen(command, stdin=subprocess.PIPE, **args) as child:
        send = data
        try:
            while not stop.is_set() and (remaining := deadline - monotonic()) > 0:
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


def _limit_resources():
    if sys.platform == "linux":
        import resource

        for kind, cap in (
            (resource.RLIMIT_AS, 768 * 1024**2),
            (resource.RLIMIT_CPU, 10),
            (resource.RLIMIT_CORE, 0),
        ):
            _, hard = resource.getrlimit(kind)
            value = cap if hard == resource.RLIM_INFINITY else min(cap, hard)
            resource.setrlimit(kind, (value, value))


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

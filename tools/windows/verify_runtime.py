"""Audit an installed Windows runtime against the original archives. No network."""

import argparse
import ast
import hashlib
import json
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def check(ok):
    if not ok:
        raise ValueError("Installer contents do not match the reviewed artifacts")


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def file_hash(path):
    with path.open("rb") as f:
        return digest(f)


def files(root):
    check(not root.is_symlink() and not root.is_junction() and root.is_dir())
    result = {}
    for path in root.rglob("*"):
        check(not path.is_symlink() and not path.is_junction())
        if path.is_dir():
            continue
        check(path.is_file())
        result[path.relative_to(root).as_posix()] = file_hash(path)
    return result


def verify(output, cache, wheel):
    # Read the expected release hashes without executing the unpacker.
    settings = {}
    for node in ast.parse((HERE / "bundle.py").read_text(encoding="utf-8-sig")).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            settings[node.targets[0].id] = node.value.value
    raw = (HERE / "windows-inputs.json").read_bytes().replace(b"\r\n", b"\n")
    check(hashlib.sha256(raw).hexdigest() == settings["LOCK_SHA"])
    pinned = json.loads(raw)
    check(len(pinned) == len({item["file"] for item in pinned}) == 21)
    archives = [(cache / p["file"], p["name"], p["size"], p["sha256"]) for p in pinned]
    archives.append(
        (wheel, "project-auditor", settings["APP_SIZE"], settings["APP_SHA"])
    )
    runtime = files(output / "runtime")
    required = {
        "python.exe",
        "pythonw.exe",
        "python314.dll",
        "python314.zip",
        "LICENSE.txt",
        "site-packages/PySide6/QtWebEngineProcess.exe",
        "site-packages/PySide6/plugins/imageformats/qico.dll",
        "site-packages/project_auditor/frontend/project-auditor.ico",
        "site-packages/PySide6/plugins/platforms/qwindows.dll",
    }
    check(required <= runtime.keys())
    # Only the interpreter's documented path list is customized.
    expected = b"python314.zip\r\n.\r\nsite-packages\r\n"
    check(runtime.pop("python314._pth") == hashlib.sha256(expected).hexdigest())
    matched = set()
    for path, name, size, sha in archives:
        with path.open("rb") as data:
            check(path.stat().st_size == size and digest(data) == sha)
            with zipfile.ZipFile(data) as archive:
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    relative = info.filename
                    key = relative if name == "cpython" else "site-packages/" + relative
                    if name == "cpython" and relative not in {
                        "python314._pth",
                        "python.cat",
                    }:
                        check(key in runtime)
                    if name == "project-auditor" and relative.startswith(
                        "project_auditor/"
                    ):
                        check(key in runtime)
                    if key not in runtime or key in matched:
                        continue
                    with archive.open(info) as member:
                        if digest(member) == runtime[key]:
                            matched.add(key)
    check(matched == runtime.keys())
    site = "site-packages/"
    version = settings["APP_VERSION"]
    check(
        files(output / "licenses")
        == {
            "CPython.txt": runtime["LICENSE.txt"],
            "Project-Auditor.txt": runtime[
                site + f"project_auditor-{version}.dist-info/licenses/LICENSE"
            ],
            "Onest-OFL.txt": runtime[site + "project_auditor/frontend/fonts/OFL"],
        }
    )
    path = output / "THIRD-PARTY-NOTICES.txt"
    check(path.is_file() and not path.is_symlink() and not path.is_junction())
    notice = path.read_text(encoding="utf-8")
    check(version in notice and all(item["sha256"] in notice for item in pinned))
    check("INTERNAL REVIEW" not in notice)
    print(
        f"Verified {len(runtime)} files against {len(archives)} archives, isolated path configuration and three license copies."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    verify(args.output, args.cache, args.wheel)

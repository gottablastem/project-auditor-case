"""Build the desktop wheel from a clean LF checkout, offline with Python 3.12+.

Run python -I tools/build_wheel.py OUTPUT_DIRECTORY. No imported application
code, build plugins, downloaded dependencies, local configuration or globbed
files become part of the archive. Keep the approved input list explicit.
"""

import base64
import csv
import hashlib
import io
import sys
import tomllib
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

SOURCE = Path(__file__).resolve().parents[1] / "source"
VERSION = "3.0.4"
DIST = f"project_auditor-{VERSION}.dist-info"
WHEEL = f"project_auditor-{VERSION}-py3-none-any.whl"
MODULES = (
    "__init__",
    "briefing",
    "corporate",
    "currency",
    "desktop_load",
    "desktop_save",
    "desktop_security",
    "document_review",
    "files",
    "financial_audit",
    "import_worker",
    "language",
    "models",
    "office",
    "operations",
    "performance",
    "preferences",
    "reporting",
    "scenario_analysis",
    "vault",
    "workspace",
)
FRONTEND = (
    "app.js",
    "chart.js",
    "controls.js",
    "corporate.js",
    "fonts/OFL",
    "fonts/onest-variable.woff2",
    "index.html",
    "interactions.js",
    "motion.js",
    "performance.js",
    "preferences.js",
    "project-auditor.ico",
    "project-auditor.png",
    "style.css",
    "views.js",
)
SAMPLES = (
    "actuals.json",
    "brief.txt",
    "manufacturing.json",
    "project.json",
    "risks.json",
)
ENTRY = b'''"""Start the installed desktop using its original application entry point."""

from runpy import run_module


def main():
    run_module("project_auditor.desktop", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
'''


def source_bytes(name):
    path = SOURCE / name
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f"Expected a regular file: {name}")
    return path.read_bytes()


def metadata():
    project = tomllib.loads(source_bytes("pyproject.toml").decode("utf-8"))["project"]
    if project["name"] != "project-auditor" or project["version"] != VERSION:
        raise ValueError("Unexpected desktop version")
    fields = [
        "Metadata-Version: 2.4",
        "Name: project-auditor",
        f"Version: {VERSION}",
        "Summary: " + project["description"],
        "Requires-Python: " + project["requires-python"],
        "License-File: LICENSE",
        "License-File: frontend/fonts/OFL",
    ]
    fields.extend("Requires-Dist: " + spec for spec in project["dependencies"])
    for extra, specs in project["optional-dependencies"].items():
        fields.append("Provides-Extra: " + extra)
        fields.extend(f'Requires-Dist: {spec}; extra == "{extra}"' for spec in specs)
    if any("\r" in line or "\n" in line for line in fields):
        raise ValueError("Invalid metadata header")
    return ("\n".join(fields) + "\n\n").encode()


def contents():
    yield "project_auditor/__main__.py", ENTRY
    yield "project_auditor/desktop.py", source_bytes("app.py")
    for module in MODULES:
        name = f"project_auditor/{module}.py"
        yield name, source_bytes("src/" + name)
    for sample in SAMPLES:
        name = "project_auditor/sample/" + sample
        yield name, source_bytes("src/" + name)
    for asset in FRONTEND:
        name = "frontend/" + asset
        yield "project_auditor/" + name, source_bytes(name)
    for notice in ("LICENSE", "frontend/fonts/OFL"):
        yield f"{DIST}/licenses/{notice}", source_bytes(notice)
    yield f"{DIST}/METADATA", metadata()
    yield (
        f"{DIST}/WHEEL",
        (
            b"Wheel-Version: 1.0\nGenerator: project-auditor\n"
            b"Root-Is-Purelib: true\nTag: py3-none-any\n\n"
        ),
    )
    yield (
        f"{DIST}/entry_points.txt",
        b"[gui_scripts]\nproject-auditor = project_auditor.__main__:main\n",
    )


def entry(name):
    # Explicit Unix metadata and no compression make the bytes independent
    # of the OS, wall clock, umask and zlib version on each builder.
    info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    info.compress_type = ZIP_STORED
    return info


def build(dest):
    dest.mkdir(parents=True, exist_ok=True)
    records = io.StringIO(newline="")
    writer = csv.writer(records, lineterminator="\n")
    record = f"{DIST}/RECORD"
    output = dest / WHEEL
    with ZipFile(output, "x", allowZip64=False) as archive:
        for name, data in contents():
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest())
            writer.writerow(
                (name, "sha256=" + digest.decode("ascii").rstrip("="), len(data))
            )
            archive.writestr(entry(name), data)
        writer.writerow((record, "", ""))
        archive.writestr(entry(record), records.getvalue().encode())
    return output


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -I tools/build_wheel.py OUTPUT_DIRECTORY")
    result = build(Path(sys.argv[1]))
    print(hashlib.sha256(result.read_bytes()).hexdigest(), result.name)

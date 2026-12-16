import csv
import json
import re
from decimal import Decimal
from io import BytesIO, StringIO
from itertools import islice
from pathlib import Path

from .models import Project

MAX_FILE_BYTES = 5_000_000
# JSON/CSV represent a single short record, not general-purpose documents.
MAX_RECORD_BYTES = 256_000


def check(name, data):
    ext = Path(name).suffix.lower()
    if not 0 < len(data) <= MAX_FILE_BYTES:
        raise ValueError("Use a nonempty file up to 5 MB.")
    if ext in (".json", ".csv") and len(data) > MAX_RECORD_BYTES:
        raise ValueError("Input record too large")
    if ext in [".xlsx", ".docx"]:
        from .office import check_package

        check_package(data, ext)
    elif ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF header.")
    elif ext not in [".json", ".csv", ".txt"] or re.search(
        rb"[\x00-\x08\x0b\x0e-\x1f]", data
    ):
        raise ValueError("Unsupported file or binary content.")
    return ext


def unique_fields(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate JSON fields. Use each field once.")
    return dict(pairs)


def project(name, data):
    ext = check(name, data)
    if ext == ".json":
        return Project.model_validate(
            json.loads(
                data.decode("utf-8-sig"),
                object_pairs_hook=unique_fields,
                parse_float=Decimal,
            )
        )
    if ext == ".csv":
        reader = csv.reader(StringIO(data.decode("utf-8-sig")), strict=True)
        rows = list(islice(reader, 3))
    elif ext == ".xlsx":
        from openpyxl import load_workbook

        book = load_workbook(BytesIO(data), keep_links=False, read_only=True)
        try:
            sheet = book.active
            if not sheet or not hasattr(sheet, "reset_dimensions"):
                raise ValueError("Expected an active worksheet.")
            # Worksheet dimensions are a hint, not a trustworthy data boundary.
            sheet.reset_dimensions()
            rows = []
            for cells in islice(sheet.iter_rows(), 3):
                if len(cells) > 50 or any(c.data_type in ("f", "e") for c in cells):
                    raise ValueError("Use literal values in at most 50 columns.")
                rows.append([c.value for c in cells])
            if len(rows) == 2 and len(rows[1]) < len(rows[0]):
                rows[1].extend([None] * (len(rows[0]) - len(rows[1])))
        finally:
            book.close()
    else:
        raise ValueError("Expected JSON, CSV or XLSX.")
    if len(rows) != 2 or len(rows[0]) > 50 or len(set(rows[0])) != len(rows[0]):
        raise ValueError("Expected unique headers and one project.")
    return Project.model_validate(
        {k: None if v == "" else v for k, v in zip(*rows, strict=True)}
    )


def safe(x):
    if not isinstance(x, str):
        return x
    x = re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f]", "", x)
    # Spreadsheet readers vary in how they handle spacing and Unicode
    # presentation forms. Inspect a normalized prefix, keep the displayed text.
    prefix = x.lstrip()
    if prefix and not prefix[0].isascii():
        import unicodedata

        prefix = unicodedata.normalize("NFKC", x).lstrip()
    return (
        "'" + x
        if prefix.startswith(("=", "+", "-", "@")) or x.startswith(("\t", "\r", "\n"))
        else x
    )


def export(
    rows, *, delimiter=",", jira_import=False, decimal_comma=False, columns=None
):
    out = StringIO()
    writer = csv.writer(out, delimiter=delimiter)
    if rows or columns:
        keys = list(columns or rows[0])
        writer.writerow([safe(key) for key in keys])
        for row in rows:
            values = []
            for key in keys:
                value = row[key]
                if decimal_comma and isinstance(value, Decimal):
                    values.append(format(value, "f").replace(".", ","))
                else:
                    values.append(
                        safe(
                            value
                            if jira_import and key == "Assignee"
                            else redact(value)
                        )
                    )
            writer.writerow(values)
    return out.getvalue().encode("utf-8-sig")


# Mask mailbox tokens, not just validated ASCII addresses. Keep Unicode marks,
# punycode suffixes and alternate IDN dots together; leave surrounding prose.
_MAIL_ATOM = r'[^\s<>()\[\]:;,"@\\]'
_MAIL_LABEL = r"""[^\s<>()\[\]:;,!?'"@\\/.。．｡]"""
# A standard mailbox local part is at most 64 bytes. Bounding the quoted
# scan to 64 characters keeps searches local even in heavily quoted notes.
_MAIL_ADDRESS = re.compile(
    rf'(?:"(?:[^"\\\r\n]|\\.){{0,64}}+"|(?<!{_MAIL_ATOM}){_MAIL_ATOM}+)@'
    rf"{_MAIL_LABEL}+(?:[.。．｡]{_MAIL_LABEL}+)+"
)


def redact(x):
    if not isinstance(x, str) or "@" not in x:
        return x
    return _MAIL_ADDRESS.sub("[redacted]", x)

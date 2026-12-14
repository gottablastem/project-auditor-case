"""Preflight data-only Office packages before handing them to the readers."""

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from defusedxml.ElementTree import iterparse


def check_package(data, ext):
    required = "xl/workbook.xml" if ext == ".xlsx" else "word/document.xml"
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > 500 or sum(e.file_size for e in entries) > 20_000_000:
                raise ValueError("Office file exceeds import limits.")
            seen = set()
            for entry in entries:
                name = entry.filename.casefold()
                if (
                    name in seen
                    or entry.flag_bits & 1
                    or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or name.startswith("/")
                    or "\\" in name
                    or ".." in name.split("/")
                    or name.endswith("vbaproject.bin")
                    or any(
                        part in {"embeddings", "activex", "externallinks"}
                        for part in name.split("/")
                    )
                ):
                    raise ValueError("Unsupported Office package.")
                seen.add(name)
            if not {required, "[content_types].xml", "_rels/.rels"} <= seen:
                raise ValueError("Wrong Office document type.")
            for entry in entries:
                if entry.filename.casefold().endswith((".xml", ".rels")):
                    with archive.open(entry) as stream:
                        _check_xml(stream)
    except BadZipFile as exc:
        raise ValueError("Invalid Office package.") from exc


def _check_xml(stream):
    # Do not resolve entities, use DTDs or extract files to the filesystem.
    for _, node in iterparse(stream, forbid_dtd=True):
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in ("Override", "Default"):
            mime = node.get("ContentType", "").casefold()
            if any(
                word in mime
                for word in ("macroenabled", "vbaproject", "activex", "oleobject")
            ):
                raise ValueError("Active Office content is not supported.")
        elif tag == "Relationship":
            kind = node.get("Type", "").rsplit("/", 1)[-1].casefold()
            # Ordinary hyperlinks are inert text; importers never follow them.
            if (
                node.get("TargetMode", "").casefold() == "external"
                and kind != "hyperlink"
            ) or kind in (
                "vbaproject",
                "oleobject",
                "attachedtemplate",
                "control",
                "externallink",
            ):
                raise ValueError("Linked Office content is not supported.")
        node.clear()

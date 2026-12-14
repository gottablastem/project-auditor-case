"""Offline, self-contained executive reports."""

from decimal import Decimal
from html import escape
from io import BytesIO

from .files import redact, safe

STYLE = """
body{font:14px/1.5 system-ui,sans-serif;color:#252525;margin:4vw auto;max-width:1350px;padding:0 3vw}
h1{font-size:32px;letter-spacing:-1px}h2{font-size:19px;margin-top:32px}
div{overflow:auto}table{border-collapse:collapse;min-width:100%;font-variant-numeric:tabular-nums}
td,th{padding:10px 14px;text-align:left;border-bottom:1px solid #d5d5d5}
th{background:#272728;color:#fff;white-space:nowrap}tr:nth-child(even){background:#f4f4f4}
@media print{body{margin:0;padding:0;font:8.5pt/1.3 Arial,sans-serif}div{overflow:visible}
h1{font-size:18pt}h2{font-size:12pt;margin:14pt 0 5pt}
table{width:100%;table-layout:fixed}td,th{padding:3px;white-space:normal;overflow-wrap:anywhere}
thead{display:table-header-group}th{background:#fff;color:#000;hyphens:auto}
tr{break-inside:avoid}h1,h2{break-after:avoid}@page{size:A4 landscape;margin:10mm}}
"""


def _places(value):
    # Conversion has already rounded each amount to its reporting currency.
    return max(0, min(3, -value.as_tuple().exponent))


def _display(value, ru):
    if not isinstance(value, Decimal):
        return value
    text = f"{value:,.{_places(value)}f}"
    return text.replace(",", " ").replace(".", ",") if ru else text


def _value(row, key):
    value = row.get(key)
    return "N/A" if value is None else redact(value)


def _html_table(name, columns, rows, ru):
    yield f"<h2>{escape(name)}</h2><div><table><thead><tr>"
    yield from (f"<th>{escape(key)}</th>" for key in columns)
    yield "</tr></thead><tbody>"
    for row in rows:
        yield "<tr>"
        for key in columns:
            yield f"<td>{escape(str(_display(_value(row, key), ru)))}</td>"
        yield "</tr>"
    yield "</tbody></table></div>"


def _worksheet(workbook, name, columns, rows, ru):
    from openpyxl.styles import Alignment, Font, PatternFill

    sheet = workbook.create_sheet(name)
    sheet.freeze_panes = "B2"
    sheet.sheet_view.showGridLines = False
    sheet.print_title_rows = "1:1"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = sheet.ORIENTATION_LANDSCAPE
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.row_dimensions[1].height = 24
    font = Font(name="Calibri", bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="282829")
    heading = Alignment(horizontal="left", vertical="center")
    wrapped = Alignment(wrap_text=True, vertical="top")
    for col, key in enumerate(columns, 1):
        header = sheet.cell(1, col, safe(key))
        header.font, header.fill, header.alignment = font, fill, heading
        width = len(str(header.value))
        for index, row in enumerate(rows, 2):
            value = _value(row, key)
            width = max(width, len(str(_display(value, ru))))
            cell = sheet.cell(index, col, safe(value))
            if isinstance(value, Decimal):
                places = _places(value)
                cell.number_format = "#,##0" + ("." + "0" * places if places else "")
            if isinstance(cell.value, str) and len(cell.value) > 55:
                cell.alignment = wrapped
                height = sheet.row_dimensions[index]
                height.height = max(
                    height.height or 0, min(250, 18 * (1 + len(cell.value) // 48))
                )
        sheet.column_dimensions[header.column_letter].width = min(60, width + 6)
    if len(rows) > 1:
        sheet.auto_filter.ref = sheet.dimensions


def _save_xlsx(workbook, out):
    """Stream plain report sheets into the in-memory ZIP, not temporary XML files."""
    from zipfile import ZIP_DEFLATED, ZipFile

    from openpyxl.worksheet._writer import WorksheetWriter
    from openpyxl.writer.excel import ExcelWriter

    # Adapter for the pinned openpyxl version. Workbook.save(BytesIO()) still
    # stages worksheets in the OS temp directory. Keep this local to our
    # report writer; never monkey-patch the library or change global temp paths.
    class ReportWriter(ExcelWriter):
        def write_worksheet(self, sheet):
            if sheet._images or sheet._charts or sheet.parent.write_only:
                raise ValueError("Expected a plain report worksheet.")
            with self._archive.open(sheet.path.lstrip("/"), "w") as target:
                writer = WorksheetWriter(sheet, out=target)
                writer.write()
            sheet._rels = writer._rels
            self.manifest.append(sheet)

    with ZipFile(out, "w", compression=ZIP_DEFLATED) as archive:
        ReportWriter(workbook, archive).write_data()


def reports(tables, ru=False, *, kind=None):
    """Build both formats by default; single-format exports skip the other renderer."""
    if kind not in (None, "html", "xlsx"):
        raise ValueError("Unsupported report format")
    out = BytesIO()
    title = "Управленческий отчёт" if ru else "Executive review"
    lang = "ru" if ru else "en"
    html = (
        f'<!doctype html><html lang="{lang}"><meta charset="utf-8">'
        '<meta http-equiv="Content-Security-Policy" '
        "content=\"default-src 'none'; style-src 'unsafe-inline'; "
        "base-uri 'none'; form-action 'none'\">"
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title><style>{STYLE}</style><h1>{title}</h1>"
    )
    fragments = [html]
    workbook = None
    if kind != "html":
        from openpyxl import Workbook

        workbook = Workbook()
        workbook.remove(workbook.active)
    fallback = {"Результат": "Нет записей"} if ru else {"Result": "No entries"}
    for name, entries in tables.items():
        rows = entries or [fallback]
        # Union in encounter order: later rows may include extra driver fields.
        columns = list(dict.fromkeys(key for row in rows for key in row))
        if kind != "xlsx":
            fragments.extend(_html_table(name, columns, rows, ru))
        if workbook is not None:
            _worksheet(workbook, name, columns, rows, ru)
    if workbook is not None:
        _save_xlsx(workbook, out)
    return ("" if kind == "xlsx" else "".join(fragments)), out.getvalue()

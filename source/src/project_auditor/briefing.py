"""One-page management brief rendered locally with Qt and system fonts."""

from io import BytesIO
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QRect, QStandardPaths, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontInfo,
    QPageSize,
    QPainter,
    QPdfWriter,
)

from .files import redact
from .language import translate


class BriefFontError(ValueError):
    """The PDF backend could not render searchable text."""


def _brief_font(ru):
    # The Windows offscreen plugin uses FreeType, not the native font database.
    # Register a local TrueType family for this process only if needed.
    script = QFontDatabase.Cyrillic if ru else QFontDatabase.Latin
    available = QFontDatabase.families(script)
    for name in ("Arial", "Segoe UI", "Liberation Sans", "DejaVu Sans", "Noto Sans"):
        if name in available:
            return QFont(name)
    if available and QFontInfo(QFont()).family():
        return QFont()
    for folder in QStandardPaths.standardLocations(QStandardPaths.FontsLocation):
        for regular, bold in (
            ("arial.ttf", "arialbd.ttf"),
            ("segoeui.ttf", "segoeuib.ttf"),
            ("truetype/dejavu/DejaVuSans.ttf", "truetype/dejavu/DejaVuSans-Bold.ttf"),
        ):
            path = Path(folder) / regular
            if not path.is_file():
                continue
            index = QFontDatabase.addApplicationFont(str(path))
            names = QFontDatabase.applicationFontFamilies(index)
            if names:
                QFontDatabase.addApplicationFont(str(Path(folder) / bold))
                return QFont(names[0])
    raise BriefFontError


def paint_brief(workspace, ru, data):
    """Render the prepared view on the Qt GUI thread."""
    plan = data["summary"]
    rate = workspace.exchange

    def tr(key):
        return translate(key, ru)

    def local(en, rus):
        return rus if ru else en

    def amount(value):
        digits = rate.digits
        value = f"{value:,.{digits}f}"
        return value.replace(",", " ").replace(".", ",") if ru else value

    base_font = _brief_font(ru)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    writer = QPdfWriter(buffer)
    writer.setPageSize(QPageSize(QPageSize.A4))
    writer.setResolution(144)
    writer.setTitle(local("Decision brief", "Сводка для руководителя"))
    writer.setCreator("Project Auditor")
    painter = QPainter(writer)
    width = writer.width() - 64

    def label(
        y, text, x=0, size=11, bold=False, right=False, span=None, color="#222325"
    ):
        font = QFont(base_font)
        font.setPointSize(size)
        font.setBold(bold)
        painter.setFont(font)
        painter.setPen(QColor(color))
        rect = QRect(32 + x, y, span or width, 68)
        line = " ".join(redact(str(text)).split())
        trimmed = painter.fontMetrics().elidedText(line, Qt.ElideRight, rect.width())
        painter.drawText(
            rect, Qt.AlignTop | (Qt.AlignRight if right else Qt.AlignLeft), trimmed
        )

    def section(y, title):
        painter.fillRect(32, y, width, 2, QColor("#b7b9ba"))
        label(y + 18, title, bold=True, color="#226653")

    try:
        title = local("Decision brief", "Сводка для руководителя")
        if data["demo"]:
            title += local("   /   Synthetic data", "   /   Демонстрационные данные")
        label(18, title, bold=True)
        label(85, workspace.project.name, size=22, bold=True)
        label(
            170,
            f"{workspace.project.months} "
            + local("months", "мес.")
            + f"    /    {rate.target}    /    1 {rate.source} = {rate.rate:f} {rate.target}",
        )
        section(242, local("Operating plan", "Операционный план"))
        for i, k in enumerate(["Revenue", "Expenses", "Operating", "Flow"]):
            label(310 + i * 50, tr(k))
            label(310 + i * 50, amount(plan[k]), right=True, bold=True)
        label(520, local("Spend minus budget", "Расходы минус бюджет"))
        label(520, amount(data["variance"]), right=True, bold=True)
        section(600, local("Net cash flow by scenario", "Чистый поток по сценариям"))
        for i, (name, model) in enumerate(data["models"].items()):
            label(670 + i * 46, tr(name))
            label(670 + i * 46, amount(model["summary"]["Flow"]), right=True)
        rows = data["comparisons"]
        section(
            850, local("Reported months", "Месяцы с фактом") + f"   /   {len(rows)}"
        )
        for i, k in enumerate(["SalesDelta", "ProfitDelta"]):
            label(915 + i * 47, tr(k))
            label(
                915 + i * 47,
                amount(sum(row[k] for row in rows)) if rows else "N/A",
                right=True,
            )
        active = sum(
            r["Priority"] == "Critical" and r["Status"] != "Closed"
            for r in data["risks"]
        )
        pending = [a for a in data["actions"] if a["Status"] != "Done"]
        pending.sort(
            key=lambda a: ["Highest", "High", "Medium", "Low"].index(a["Priority"])
        )
        section(
            1040,
            tr("Critical risks")
            + f"   {active}     /     "
            + local("Pending actions", "Открытые задачи")
            + f"   {len(pending)}",
        )
        for i, task in enumerate(pending[:4]):
            label(
                1110 + i * 54,
                tr(task["Priority"]) + "    /    " + task["Summary"],
                size=10,
            )
        section(1350, local("Scope", "Границы анализа"))
        label(
            1410,
            local(
                "Immediate collection. Excludes tax, debt and discounting.",
                "Оплата сразу. Без налогов, долга и дисконтирования.",
            ),
            size=10,
        )
        label(
            1453,
            local(
                "Up to four open tasks shown. See XLSX for the full review.",
                "До четырёх открытых задач. Полный отчёт доступен в XLSX.",
            ),
            size=10,
        )
    finally:
        painter.end()
    return bytes(buffer.data())


def verify_brief(payload, ru, currency):
    """Validate the rendered text before opening or replacing a user file."""
    from pypdf import PdfReader

    # A fontless Qt backend can emit a valid A4 page containing only boxes.
    try:
        text = "".join(PdfReader(BytesIO(payload)).pages[0].extract_text().split())
    except Exception as exc:
        raise BriefFontError from exc
    if ("Сводка" if ru else "Decision") not in text or currency not in text:
        raise BriefFontError


def briefing(workspace, ru):
    payload = paint_brief(workspace, ru, workspace.analysis(ru))
    verify_brief(payload, ru, workspace.exchange.target)
    return payload

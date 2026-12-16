import re
from decimal import Decimal
from io import BytesIO, StringIO

from .currency import SYMBOLS
from .files import check
from .financial_audit import finding
from .scenario_analysis import defaults, simulate

sections = {
    "Executive Summary": "executive summary|project overview|project summary|резюме проекта|описание проекта|краткое описание",
    "Market Analysis": "market analysis|market research|target market|анализ рынка|исследование рынка|целевой рынок",
    "Business Model": "business model|revenue model|бизнес модель|модель монетизации",
    "Financial Plan": "financial plan|financial forecast|budget plan|финансовый план|финансовая модель|бюджет проекта",
    "Risk Assessment": "risk assessment|risk register|risk analysis|оценка рисков|реестр рисков|анализ рисков",
    "Implementation Roadmap": "implementation roadmap|implementation plan|milestones|дорожная карта|план реализации|этапы проекта",
    "KPIs": "kpis?|key performance indicators|ключевые показатели|ключевые показатели эффективности|кпи",
}


MAX_DOCUMENT_CHARS = 500_000


def _bounded_text(parts):
    """Preserve the old newline separators, including empty pages and cells."""
    out = StringIO()
    for pos, part in enumerate(parts):
        if out.tell() + (pos > 0) + len(part) > MAX_DOCUMENT_CHARS:
            raise ValueError("Text exceeds 500,000 characters.")
        if pos:
            out.write("\n")
        out.write(part)
    return out.getvalue()


def _docx_text(doc):
    # The review format lists body paragraphs before all table cells.
    for paragraph in doc.paragraphs:
        yield paragraph.text
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                yield cell.text


def extract(name, data):
    ext = check(name, data)
    if ext == ".txt":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1251")
    elif ext == ".pdf":
        from pypdf import PdfReader

        pdf = PdfReader(BytesIO(data))
        if len(pdf.pages) > 100:
            raise ValueError("Limit PDFs to 100 pages.")
        text = _bounded_text(page.extract_text() or "" for page in pdf.pages)
    elif ext == ".docx":
        from docx import Document

        text = _bounded_text(_docx_text(Document(BytesIO(data))))
    else:
        raise ValueError("Expected PDF, DOCX or TXT.")
    if not text.strip():
        raise ValueError("No readable text. Run OCR locally for scanned pages.")
    if len(text) > MAX_DOCUMENT_CHARS:
        raise ValueError("Text exceeds 500,000 characters.")
    return text


ALIASES = {
    "финансирование": "funding",
    "бюджет": "budget",
    "инвестиции": "investment",
    "цена": "price",
    "выручка": "revenue",
    "расходы": "expenses",
}
LABEL = re.compile(
    r"^[-•*]?\s*(funding|budget|investment|price|revenue|expenses|финансирование|бюджет|инвестиции|цена|выручка|расходы)(?:\s+проекта)?\s*[:=—–-]",
    re.I,
)
TOKEN = r"(?:[a-z]{3}|R\$|[$€₽£¥₹₸₺₩₴₪₫]|руб(?:лей|ля|ль|\.?)?)"
CLAIM = re.compile(
    rf"({TOKEN})?\s*(\d[\d., \u00a0\u202f]*?)\s*(тыс|млн)?\.?\s*({TOKEN})?", re.I
)
CURRENCIES = {v: k for k, v in SYMBOLS.items()}


def parse_claim(text, default, russian):
    """Parse only a complete amount. Leave ambiguous grouping for manual review."""
    if len(text) > 120 or not (m := CLAIM.fullmatch(text)):
        return None
    if m[1] and m[4]:
        return None
    token = (m[1] or m[4] or default).upper()
    currency = CURRENCIES.get(token, token)
    if token.startswith("РУБ"):
        currency = "RUB"
    elif token == "¥" and default == "CNY":
        currency = "CNY"
    raw = " ".join(m[2].split())
    if re.fullmatch(r"\d{1,3}(?:\.\d{3}){2,}(?:,\d{1,2})?", raw):
        raw = raw.replace(".", "")
    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?", raw):
        if russian and raw.count(",") == 1 and "." not in raw:
            return None
        raw = raw.replace(",", "")
    if (
        not re.fullmatch(r"(?:\d+|\d{1,3}(?: \d{3})+)(?:[.,]\d{1,2})?", raw)
        or len(raw) > 25
    ):
        return None
    factor = {"тыс": 1000, "млн": 1000000}.get((m[3] or "").lower(), 1)
    return Decimal(raw.replace(" ", "").replace(",", ".")) * factor, currency


def review(name, text, p):
    flat = " ".join(re.findall(r"\w+", text.lower()))
    presence = {
        k: bool(re.search(r"\b(" + pattern + r")\b", flat))
        for k, pattern in sections.items()
    }
    issues = []

    def add(code, title, source, a, b):
        # One finding also generates a task, report rows and history entries.
        if len(issues) >= 1_000:
            raise ValueError("Too many document findings")
        issues.append(
            finding(
                "DOC-" + code,
                "Documentation",
                "Medium",
                title,
                source,
                a,
                b,
                "Decision inputs may be incomplete",
                "Verify the brief with the project lead",
                True,
            )
        )

    for k, v in presence.items():
        if not v:
            add(
                k.split()[0], "Section not detected", name + " / " + k, "No match", None
            )
    month_one = None
    for i, line in enumerate(text.splitlines(), 1):
        match = LABEL.match(line.strip())
        if not match:
            continue
        label = match[1].lower()
        field = ALIASES.get(label, label)
        source = f"{name} / line {i}"
        rest = line.strip()[match.end() :]
        if match[0][-1] in "—–-" and (
            not rest[:1].isspace()
            or not re.match(rf"(?:{TOKEN}\s*)?\d", rest.lstrip(), re.I)
        ):
            continue
        parsed = parse_claim(rest.strip(), p.currency, label in ALIASES)
        if parsed is None:
            add(str(i), "Verify " + field, source, "Not checked", None)
            continue
        amount, currency = parsed
        if currency != p.currency:
            add(str(i), "Verify currency for " + field, source, currency, p.currency)
        else:
            expected = getattr(p, field)
            if expected is None and field in ("revenue", "expenses"):
                if month_one is None:
                    _, months = simulate(p, defaults(p))
                    month_one = months[0]
                expected = month_one[field.capitalize()]
            if amount != expected:
                add(str(i), "Verify " + field, source, amount, expected)
    return presence, issues

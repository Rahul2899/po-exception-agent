"""Render an order confirmation as a real PDF (reportlab, text layer included).

Four layouts show the same facts: table, list, two_column, letter. The look is invented; the
only promise is that every value stays on one line, so pdfplumber reads it back whole.
"""

from collections.abc import Callable
from io import BytesIO
from typing import Literal
from xml.sax.saxutils import escape

from pydantic import BaseModel
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Flowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from poagent.models import Supplier
from poagent.synth.emails import BUYER, Contact, Lang, LineText
from poagent.synth.profiles import Layout

WIDTH = A4[0] - 40 * mm
ACCENTS = ["#1f4e79", "#7b2d26", "#2e6b3f", "#5b3f8c", "#8a5a00", "#2b6777"]
LABELS: dict[Lang, dict[str, str]] = {
    "de": {
        "title": "AUFTRAGSBESTÄTIGUNG",
        "your_order": "Ihre Bestellung",
        "supplier": "Lieferant",
        "date": "Datum",
        "customer": "Kunden-Nr.",
        "ref": "Beleg-Nr.",
        "pos": "Pos.",
        "code": "Art.-Nr.",
        "desc": "Bezeichnung",
        "qty": "Menge",
        "price": "Preis",
        "delivery": "Liefertermin",
        "net": "Nettosumme",
        "vat": "MwSt. {r} %",
        "gross": "Gesamtbetrag",
        "terms": "Zahlungsbedingungen",
        "page": "Seite {n} von {m}",
        "position": "Position",
        "part": "Teil {i}:",
        "subject": "Auftragsbestätigung zu Ihrer Bestellung {po}",
        "hello": "Sehr geehrte Damen und Herren,",
        "letter_intro": "wir danken für Ihren Auftrag und bestätigen Ihre Bestellung wie folgt:",
        "letter_price": "zum Preis von",
        "letter_when": "Lieferung:",
        "bye": "Mit freundlichen Grüßen",
        "conditions": "Allgemeine Verkaufs- und Lieferbedingungen",
        "detail": "Zolltarifnummer {hs} · Ursprung {co} · Werkszeugnis 3.1",
        "batch": "Chargen-Nr. {b} · Verpackung nach Absprache",
        "plan": "Lieferung frei Haus, Teillieferungen nur nach Vereinbarung",
    },
    "en": {
        "title": "ORDER CONFIRMATION",
        "your_order": "Your order",
        "supplier": "Supplier",
        "date": "Date",
        "customer": "Customer no.",
        "ref": "Document no.",
        "pos": "Item",
        "code": "Item no.",
        "desc": "Description",
        "qty": "Quantity",
        "price": "Price",
        "delivery": "Delivery",
        "net": "Net total",
        "vat": "VAT {r} %",
        "gross": "Total amount",
        "terms": "Payment terms",
        "page": "Page {n} of {m}",
        "position": "Item",
        "part": "Part {i}:",
        "subject": "Order confirmation for your PO {po}",
        "hello": "Dear Sir or Madam,",
        "letter_intro": "thank you for your order. We confirm it as follows:",
        "letter_price": "at a price of",
        "letter_when": "Delivery:",
        "bye": "Yours faithfully,",
        "conditions": "General terms of sale and delivery",
        "detail": "Tariff no. {hs} · Origin {co} · Mill certificate 3.1",
        "batch": "Batch no. {b} · Packing as agreed",
        "plan": "Delivered free of charge, partial deliveries by agreement only",
    },
}
CLAUSES: dict[Lang, list[str]] = {
    "de": [
        "1. Es gelten ausschließlich unsere Allgemeinen Verkaufs- und Lieferbedingungen.",
        "2. Lieferfristen beginnen mit dem Datum dieser Auftragsbestätigung.",
        "3. Die Ware bleibt bis zur vollständigen Bezahlung unser Eigentum.",
        "4. Mängelrügen sind innerhalb von 8 Tagen nach Wareneingang schriftlich anzuzeigen.",
        "5. Preisänderungen aufgrund von Rohstoffzuschlägen bleiben vorbehalten.",
        "6. Erfüllungsort und Gerichtsstand ist der Sitz unseres Unternehmens.",
    ],
    "en": [
        "1. Only our general terms of sale and delivery apply.",
        "2. Delivery periods start on the date of this order confirmation.",
        "3. The goods remain our property until paid in full.",
        "4. Complaints must be notified in writing within 8 days of receipt of goods.",
        "5. Price changes due to raw material surcharges remain reserved.",
        "6. Place of performance and jurisdiction is the seat of our company.",
    ],
}


class PdfDoc(BaseModel):
    """Everything one PDF shows. All values are already formatted strings."""

    supplier: Supplier
    contact: Contact
    lang: Lang
    po_number: str
    doc_no: str
    doc_date: str
    customer_no: str
    lines: list[LineText]
    totals: list[tuple[str, str]] = []  # (label, value); empty when a value is missing
    terms: str = ""
    small_print: list[str] = []  # page footer, last entry may be an injected instruction
    long: bool = False  # more detail rows per line, so the order runs over several pages
    seed: int = 0  # picks the invented letterhead colour and detail numbers


def _styles() -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("base", fontName="Helvetica", fontSize=8.5, leading=11)
    return {
        "base": base,
        "bold": ParagraphStyle("bold", parent=base, fontName="Helvetica-Bold"),
        "title": ParagraphStyle(
            "title", parent=base, fontName="Helvetica-Bold", fontSize=14, leading=18
        ),
        "small": ParagraphStyle(
            "small", parent=base, fontSize=7.5, leading=9.5, textColor=colors.grey
        ),
        "right": ParagraphStyle("right", parent=base, alignment=TA_RIGHT),
        "body": ParagraphStyle("body", parent=base, fontSize=9.5, leading=13.5, spaceAfter=5),
    }


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(text), style)


def _fit(text: str, style: ParagraphStyle, width: float) -> Paragraph:
    """A one-line paragraph: the font shrinks (down to 6 pt) instead of wrapping the text."""
    size = min(
        style.fontSize,
        style.fontSize * width / max(stringWidth(text, style.fontName, style.fontSize), 1),
    )
    return _p(text, ParagraphStyle("fit", parent=style, fontSize=max(size, 6)))


def _letterhead(canvas: Canvas, doc: PdfDoc) -> None:
    accent = colors.HexColor(ACCENTS[int(doc.supplier.supplier_id[1:]) % len(ACCENTS)])
    top = A4[1] - 15 * mm
    canvas.setFillColor(accent)
    canvas.rect(20 * mm, top - 13 * mm, 13 * mm, 13 * mm, fill=1, stroke=0)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 11)
    initials = "".join(w[0] for w in doc.supplier.name.split()[:2]).upper()
    canvas.drawCentredString(26.5 * mm, top - 8.5 * mm, initials)
    canvas.setFillColor(accent)
    canvas.setFont("Helvetica-Bold", 14)
    canvas.drawString(37 * mm, top - 5 * mm, doc.supplier.name)
    canvas.setFillColor(colors.grey)
    canvas.setFont("Helvetica", 8)
    c = doc.contact
    canvas.drawString(37 * mm, top - 10 * mm, f"{c.street} · {c.city} · {doc.supplier.country}")
    canvas.drawRightString(A4[0] - 20 * mm, top - 5 * mm, f"Tel. {c.phone}")
    canvas.setStrokeColor(accent)
    canvas.line(20 * mm, top - 16 * mm, A4[0] - 20 * mm, top - 16 * mm)


def _footer(canvas: Canvas, doc: PdfDoc, label: str) -> None:
    canvas.setFillColor(colors.grey)
    canvas.setFont("Helvetica", 7)
    for i, row in enumerate(reversed(doc.small_print)):
        canvas.drawCentredString(A4[0] / 2, 17 * mm + 3.2 * mm * (i + 1), row)
    canvas.drawRightString(A4[0] - 20 * mm, 13 * mm, label)


def _numbered(doc: PdfDoc) -> type[Canvas]:
    page = LABELS[doc.lang]["page"]

    class Numbered(Canvas):  # type: ignore[misc]
        """A canvas that knows the page count, so every page says 'Seite 1 von 2'."""

        def __init__(self, *args: object, **kwargs: object) -> None:
            super().__init__(*args, **kwargs)
            self._pages: list[dict[str, object]] = []

        def showPage(self) -> None:  # noqa: N802 (reportlab API)
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                if self._pageNumber == 1:
                    _letterhead(self, doc)
                _footer(self, doc, page.format(n=self._pageNumber, m=total))
                super().showPage()
            super().save()

    return Numbered


def _meta_block(doc: PdfDoc, st: dict[str, ParagraphStyle]) -> Table:
    t = LABELS[doc.lang]
    left = [_p(BUYER, st["bold"]), _p("Einkauf", st["base"]), _p("Hafenstraße 14", st["base"])]
    left += [_p("20457 Hamburg", st["base"])]
    right = [
        f"{t['ref']}: {doc.doc_no}",
        f"{t['date']}: {doc.doc_date}",
        f"{t['your_order']}: {doc.po_number}",
        f"{t['customer']}: {doc.customer_no}",
    ]
    table = Table(
        [[left, [_p(r, st["base"]) for r in right]]], colWidths=[WIDTH * 0.55, WIDTH * 0.45]
    )
    table.setStyle(
        TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)])
    )
    return table


def _detail_rows(doc: PdfDoc, i: int) -> list[str]:
    t, n = LABELS[doc.lang], doc.seed + i
    hs = f"{7200 + (n * 37) % 700:04d} {10 + (n * 11) % 80:02d} {10 + (n * 7) % 80:02d}"
    co = ["DE", "AT", "PL", "NL", "CZ"][n % 5]
    return [
        t["detail"].format(hs=hs, co=co),
        t["batch"].format(b=f"{(n * 7919) % 90000 + 10000}"),
        t["plan"],
    ]


def _header_flow(doc: PdfDoc, st: dict[str, ParagraphStyle]) -> list[Flowable]:
    t = LABELS[doc.lang]
    return [
        Spacer(1, 20 * mm),
        _meta_block(doc, st),
        Spacer(1, 7 * mm),
        _p(t["title"], st["title"]),
        Spacer(1, 3 * mm),
    ]


def _closing_flow(doc: PdfDoc, st: dict[str, ParagraphStyle]) -> list[Flowable]:
    t = LABELS[doc.lang]
    out: list[Flowable] = [Spacer(1, 5 * mm)]
    if doc.totals:
        table = Table([[a, b] for a, b in doc.totals], colWidths=[100, 90], hAlign="RIGHT")
        table.setStyle(
            TableStyle(
                [
                    ("FONT", (0, 0), (-1, -1), "Helvetica", 8.5),
                    ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 8.5),
                    ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                    ("LINEABOVE", (0, -1), (-1, -1), 0.5, colors.black),
                ]
            )
        )
        out += [table, Spacer(1, 4 * mm)]
    if doc.terms:
        out += [_p(f"{t['terms']}: {doc.terms}", st["base"])]
    if doc.long:
        out += [PageBreak(), _p(t["conditions"], st["bold"]), Spacer(1, 2 * mm)]
        out += [_p(c, st["base"]) for c in CLAUSES[doc.lang]]
    return out


def _qty_lines(lt: LineText, doc: PdfDoc) -> tuple[str, str]:
    """Quantity and date cell text; split deliveries show one row per part."""
    if not lt.parts:
        return lt.qty, lt.date
    part = LABELS[doc.lang]["part"]
    qty = "\n".join(f"{part.format(i=i)} {q}" for i, (q, _) in enumerate(lt.parts, 1))
    return qty, "\n".join(d for _, d in lt.parts)


def _table_layout(doc: PdfDoc, st: dict[str, ParagraphStyle]) -> list[Flowable]:
    t = LABELS[doc.lang]
    rows: list[list[object]] = [[t[k] for k in ("pos", "code", "desc", "qty", "price", "delivery")]]
    spans: list[tuple[str, tuple[int, int], tuple[int, int]]] = []
    for lt in doc.lines:
        qty, when = _qty_lines(lt, doc)
        rows.append([lt.pos, lt.code, _fit(lt.desc, st["base"], 144), qty, lt.price, when])
        for note in _detail_rows(doc, int(lt.pos)) if doc.long else []:
            rows.append(["", "", _p(note, st["small"]), "", "", ""])
            spans.append(("SPAN", (2, len(rows) - 1), (5, len(rows) - 1)))
    widths = [22, 56, 150, 70, 96, 88]
    table = Table(rows, colWidths=widths, repeatRows=1)
    style = [
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 8),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e9edf2")),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black),
        ("LINEBELOW", (0, -1), (-1, -1), 0.6, colors.black),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        *spans,
    ]
    if not doc.long:
        style.append(("LINEBELOW", (0, 1), (-1, -2), 0.25, colors.lightgrey))
    table.setStyle(TableStyle(style))
    return [table]


def _list_layout(doc: PdfDoc, st: dict[str, ParagraphStyle]) -> list[Flowable]:
    t = LABELS[doc.lang]
    out: list[Flowable] = []
    for lt in doc.lines:
        qty, when = _qty_lines(lt, doc)
        head = _p(f"{t['position']} {lt.pos}   {lt.code}   {lt.desc}", st["bold"])
        facts = [f"{t['qty']}: {q}" for q in qty.split("\n")]
        row = [facts[0], f"{t['price']}: {lt.price}" if lt.price else "", ""]
        row[2] = f"{t['delivery']}: {when.split(chr(10))[0]}" if when else ""
        extra = [
            [f, "", f"{t['delivery']}: {d}"]
            for f, d in zip(facts[1:], when.split("\n")[1:], strict=False)
        ]
        table = Table([row, *extra], colWidths=[WIDTH * 0.3, WIDTH * 0.32, WIDTH * 0.38])
        table.setStyle(
            TableStyle(
                [
                    ("FONT", (0, 0), (-1, -1), "Helvetica", 8.5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ]
            )
        )
        notes = [_p(n, st["small"]) for n in _detail_rows(doc, int(lt.pos))] if doc.long else []
        out += [head, Spacer(1, 1.5 * mm), table, *notes, Spacer(1, 4 * mm)]
    return out


def _two_column_layout(doc: PdfDoc, st: dict[str, ParagraphStyle]) -> list[Flowable]:
    t = LABELS[doc.lang]
    rows: list[list[object]] = []
    for lt in doc.lines:
        qty, when = _qty_lines(lt, doc)
        left = [_p(f"{t['pos']} {lt.pos}  ·  {lt.code}", st["bold"]), _p(lt.desc, st["base"])]
        left += [_p(n, st["small"]) for n in _detail_rows(doc, int(lt.pos))] if doc.long else []
        right = [_p(f"{t['qty']}: {q}", st["base"]) for q in qty.split("\n") if q]
        right += [_p(f"{t['price']}: {lt.price}", st["base"])] if lt.price else []
        right += [_p(f"{t['delivery']}: {d}", st["base"]) for d in when.split("\n") if d]
        rows.append([left, right])
    table = Table(rows, colWidths=[WIDTH * 0.5, WIDTH * 0.5])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.HexColor("#f3f5f7"), colors.white]),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.grey),
                ("LINEBELOW", (0, 0), (-1, -2), 0.25, colors.grey),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    return [table]


def _letter_layout(doc: PdfDoc, st: dict[str, ParagraphStyle]) -> list[Flowable]:
    t = LABELS[doc.lang]
    out: list[Flowable] = [
        _p(t["subject"].format(po=doc.po_number), st["bold"]),
        Spacer(1, 4 * mm),
        _p(t["hello"], st["body"]),
        _p(t["letter_intro"], st["body"]),
    ]
    for lt in doc.lines:
        qty, when = _qty_lines(lt, doc)
        out += [_p(f"{t['pos']} {lt.pos}: {lt.desc} ({t['code']} {lt.code})", st["bold"])]
        if qty:
            out += [_p(qty.replace("\n", "; "), st["body"])]
        if lt.price:
            out += [_p(f"{t['letter_price']} {lt.price}", st["body"])]
        if when:
            out += [_p(f"{t['letter_when']} {when.replace(chr(10), '; ')}", st["body"])]
        out += [_p(n, st["small"]) for n in _detail_rows(doc, int(lt.pos))] if doc.long else []
        out += [Spacer(1, 2.5 * mm)]
    return out


def _letter_end(doc: PdfDoc, st: dict[str, ParagraphStyle]) -> list[Flowable]:
    t = LABELS[doc.lang]
    return [
        Spacer(1, 4 * mm),
        _p(t["bye"], st["body"]),
        Spacer(1, 6 * mm),
        _p(doc.contact.person, st["base"]),
        _p(doc.contact.role, st["base"]),
    ]


LAYOUTS: dict[str, Callable[[PdfDoc, dict[str, ParagraphStyle]], list[Flowable]]] = {
    "table": _table_layout,
    "list": _list_layout,
    "two_column": _two_column_layout,
    "letter": _letter_layout,
}


def render_pdf(
    layout: Layout | Literal["table", "list", "two_column", "letter"], doc: PdfDoc
) -> bytes:
    """Draw `doc` in one of four layouts; same input gives the same bytes (invariant mode)."""
    st = _styles()
    story = (
        _header_flow(doc, st)
        if layout != "letter"
        else [Spacer(1, 18 * mm), _meta_block(doc, st), Spacer(1, 8 * mm)]
    )
    story += LAYOUTS[layout](doc, st)
    story += _letter_end(doc, st) if layout == "letter" else []
    story += _closing_flow(doc, st)
    buf = BytesIO()
    template = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=22 * mm,
        bottomMargin=28 * mm,
        invariant=1,
        title=f"{LABELS[doc.lang]['title']} {doc.doc_no}",
        author=doc.supplier.name,
    )
    template.build(story, canvasmaker=_numbered(doc))
    return buf.getvalue()

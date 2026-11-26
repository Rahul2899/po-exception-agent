"""Boxes are placed by code from where the quote's words are on the page."""

from pathlib import Path

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from poagent import boxes
from poagent.config import load_config
from poagent.ingest import OcrBox
from poagent.models import RawDocument
from poagent.shapes import Quote

BASE = Path(__file__).parents[2]
CFG = load_config(BASE / "config.yaml")
DEMO = BASE / "data" / "cases" / "demo"
TEXT_DOC = RawDocument(
    doc_id="t", email_text="", attachment_text="x", attachment_source="text_layer"
)
ROWS = [
    (700, "1 AB-100 Widget blue 100 pcs 2.50 EUR 01.04.2027"),
    (680, "2 AB-200 Gadget red 100 pcs 3.10 EUR 08.04.2027"),
    (400, "Total 560.00 EUR, delivery free"),
]


def q(text: str, field: str, line: int | None = None) -> Quote:
    return Quote(text=text, field=field, line=line, verified=True)


@pytest.fixture
def text_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "attachment.pdf"
    page = canvas.Canvas(str(path), pagesize=A4)
    for y, text in ROWS:
        page.drawString(72, y, text)
    page.save()
    return path


def words(pdf: Path, doc: RawDocument = TEXT_DOC) -> list[list[OcrBox]]:
    return boxes.page_words(pdf, doc, CFG, pdf.parent / "words.json")


def test_a_quote_gets_the_union_box_of_its_words(text_pdf: Path) -> None:
    found, placed = boxes.place_boxes([q("Widget blue", "description", 1)], words(text_pdf), "")
    [box] = found
    assert box.page == 1 and box.line == 1 and box.verified
    top = 1 - 700 / A4[1]  # reportlab measures from the bottom
    assert box.y < top < box.y + box.h + 0.01
    assert 0.1 < box.x < 0.3 and box.w < 0.2
    assert placed[0].where == "page 1"


def test_a_quote_that_occurs_twice_is_boxed_in_its_items_row(text_pdf: Path) -> None:
    quotes = [
        q("AB-100", "item", 1),
        q("AB-200", "item", 2),
        q("100 pcs", "quantity", 1),
        q("100 pcs", "quantity", 2),
    ]
    found, _ = boxes.place_boxes(quotes, words(text_pdf), "")
    by_line = {b.line: b for b in found if b.field == "quantity"}
    items = {b.line: b for b in found if b.field == "item"}
    for line in (1, 2):
        assert abs(by_line[line].y - items[line].y) < 0.005
    assert by_line[1].y < by_line[2].y


def test_a_quote_not_on_the_page_gets_no_box(text_pdf: Path) -> None:
    quotes = [q("99 pcs", "quantity", 1), q("Mit freundlichen Grüßen", "description", 1)]
    found, placed = boxes.place_boxes(quotes, words(text_pdf), "Mit freundlichen Grüßen\nAnna")
    assert found == []
    assert [p.where for p in placed] == [boxes.NOT_FOUND, "email"]


def test_matching_ignores_case_spacing_and_line_wraps(text_pdf: Path) -> None:
    found, _ = boxes.place_boxes([q("widget\nBLUE 100", "description", 1)], words(text_pdf), "")
    assert len(found) == 1


def test_a_quote_inside_a_word_is_cropped() -> None:
    page = [[OcrBox("Menge:2.650kg", 0.1, 0.5, 0.4, 0.02)]]
    [box], _ = boxes.place_boxes([q("2.650 kg", "quantity", 1)], page, "")
    assert box.x == pytest.approx(0.1 + 0.4 * 6 / 13) and box.w == pytest.approx(0.4 * 7 / 13)


def test_the_multi_page_demo_pdf_renders_every_page(tmp_path: Path) -> None:
    pdf = DEMO / "d03_long_order_multi_page" / "attachment.pdf"
    sizes = boxes.render_pages(pdf, tmp_path, CFG.app.page_dpi)
    assert len(sizes) == 3 and sizes[0] == (910, 1287)
    assert sorted(p.name for p in tmp_path.glob("*.png")) == ["1.png", "2.png", "3.png"]
    assert boxes.render_pages(pdf, tmp_path, CFG.app.page_dpi) == sizes  # cached
    pages = boxes.page_words(pdf, TEXT_DOC, CFG, tmp_path / "words.json")
    found, _ = boxes.place_boxes([q("HV-1006", "item", 7)], pages, "")
    assert len(pages) == 3 and found[0].page == 1


def test_a_scan_is_boxed_from_its_ocr_words(tmp_path: Path) -> None:
    scan = DEMO / "d16_scanned_copy" / "attachment.pdf"
    doc = RawDocument(doc_id="s", email_text="", attachment_text="x", attachment_source="ocr")
    pages = boxes.page_words(scan, doc, CFG, tmp_path / "words.json")
    found, _ = boxes.place_boxes(
        [q("KZ-1008", "item", 1), q("13.05.2027", "delivery_date", 1)], pages, ""
    )
    item, when = found
    assert 0.1 < item.x < 0.2 and 0.25 < item.y < 0.35  # first table row, left column
    assert when.x > 0.7 and abs(when.y - item.y) < 0.02  # same row, right column
    assert (tmp_path / "words.json").is_file()


def test_an_unreadable_pdf_has_no_pages(tmp_path: Path) -> None:
    broken = tmp_path / "attachment.pdf"
    broken.write_bytes(b"%PDF-1.4 nothing else")
    assert boxes.render_pages(broken, tmp_path / "pages", CFG.app.page_dpi) == []


def test_a_line_reference_is_located_on_the_page_but_not_boxed() -> None:
    row = [OcrBox("Item", 0.1, 0.3, 0.05, 0.02), OcrBox("1", 0.16, 0.3, 0.01, 0.02)]
    page = [[*row, OcrBox("BF-1003", 0.18, 0.3, 0.06, 0.02)]]
    quotes = [q("Item1", "line_ref", 1), q("Item 1 BF-1003", "item", 1)]
    found, placed = boxes.place_boxes(quotes, page, "")
    assert [b.field for b in found] == ["item"]
    assert [p.where for p in placed] == ["page 1", "page 1"]

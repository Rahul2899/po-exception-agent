"""Page images and evidence boxes for the document viewer.

Boxes are placed by code: each verified quote is searched in the words of the page (the PDF text
layer, or the OCR boxes of a scan) and the box is the union of the words it covers. A model never
supplies coordinates: vision models invent them, and a wrong box looks trustworthy. A quote that
cannot be found on the page gets no box.
"""

import json
import re
from pathlib import Path
from typing import NamedTuple

import pdfplumber
import structlog
from pdfplumber.utils.exceptions import PdfminerException
from PIL import Image

from poagent.config import Config
from poagent.ingest import IMAGE_EXT, OcrBox, ocr_boxes, render_pdf
from poagent.models import RawDocument
from poagent.shapes import Box, Quote

log = structlog.get_logger()
BOXED_FIELDS = {
    "item",
    "description",
    "quantity",
    "unit_price",
    "delivery_date",
    "po_number",
    "supplier_name",
    "confirmation_date",
    "hidden_instruction",
}
NOT_FOUND = "not found on the page"
_SPACE = re.compile(r"\s+")
_MAX_IMAGE_PX = 1600  # wider uploaded images are scaled down for display
_UNREADABLE = (PdfminerException, OSError, ValueError)


class _Hit(NamedTuple):
    page: int  # 1-based
    x: float
    y: float
    w: float
    h: float


def _squash(text: str) -> str:
    """Whitespace- and case-insensitive form; lower() keeps one character per character."""
    return _SPACE.sub("", text).lower()


def attachment_of(case_dir: Path) -> Path | None:
    """The PDF or image attachment of a case folder, if there is one."""
    return next(
        (p for e in (".pdf", *IMAGE_EXT) if (p := case_dir / f"attachment{e}").is_file()), None
    )


def render_pages(attachment: Path, out_dir: Path, dpi: int) -> list[tuple[int, int]]:
    """Write <n>.png once per page (cached on disk); returns each page's pixel size."""
    sizes_file = out_dir / "sizes.json"
    if sizes_file.is_file():
        return [(w, h) for w, h in json.loads(sizes_file.read_text())]
    out_dir.mkdir(parents=True, exist_ok=True)
    images: list[Image.Image]
    try:
        if attachment.suffix == ".pdf":
            images = render_pdf(attachment, dpi)
        else:
            with Image.open(attachment) as original:
                original.thumbnail((_MAX_IMAGE_PX, _MAX_IMAGE_PX * 4))
                images = [original.convert("RGB")]
    except (*_UNREADABLE, Image.DecompressionBombError) as error:
        log.warning("pages_not_rendered", file=attachment.name, error=str(error)[:200])
        return []
    for n, page in enumerate(images, 1):
        page.save(out_dir / f"{n}.png", format="PNG")
    sizes_file.write_text(json.dumps([page.size for page in images]))
    return [page.size for page in images]


def _pdf_words(attachment: Path) -> list[list[OcrBox]]:
    with pdfplumber.open(attachment) as pdf:
        return [
            [
                OcrBox(
                    w["text"],
                    w["x0"] / page.width,
                    w["top"] / page.height,
                    (w["x1"] - w["x0"]) / page.width,
                    (w["bottom"] - w["top"]) / page.height,
                )
                for w in page.extract_words()
            ]
            for page in pdf.pages
        ]


def _ocr_words(attachment: Path, cfg: Config) -> list[list[OcrBox]]:
    """OCR boxes with the same engine, resolution and order as ingest, so the text matches."""
    if attachment.suffix != ".pdf":
        with Image.open(attachment) as image:
            return [ocr_boxes(image)]
    return [ocr_boxes(page) for page in render_pdf(attachment, cfg.ocr.scan_dpi)]


def page_words(attachment: Path, doc: RawDocument, cfg: Config, cache: Path) -> list[list[OcrBox]]:
    """The positioned words of every page: text layer, or OCR for scans; cached as JSON."""
    if cache.is_file():
        return [[OcrBox(*w) for w in page] for page in json.loads(cache.read_text())]
    try:
        scanned = doc.attachment_source in ("ocr", "unreadable")
        words = _ocr_words(attachment, cfg) if scanned else _pdf_words(attachment)
    except (*_UNREADABLE, RuntimeError) as error:
        log.warning("words_not_read", file=attachment.name, error=str(error)[:200])
        return []
    cache.write_text(json.dumps(words))
    return words


class _PageText:
    """A page's words as one squashed string, with the word and offset of every character."""

    def __init__(self, words: list[OcrBox]) -> None:
        self.words = words
        self.owner: list[tuple[int, int]] = []
        for wi, word in enumerate(words):
            self.owner += [(wi, ci) for ci in range(len(_squash(word.text)))]
        self.text = "".join(_squash(w.text) for w in words)

    def hits(self, quote: str, page: int) -> list[_Hit]:
        """Every place the squashed quote occurs, as the union box of the words it covers."""
        found, start = [], self.text.find(quote)
        while quote and start >= 0:
            found.append(self._box(start, start + len(quote) - 1, page))
            start = self.text.find(quote, start + 1)
        return found

    def _box(self, first: int, last: int, page: int) -> _Hit:
        (w0, c0), (w1, c1) = self.owner[first], self.owner[last]
        rects = []
        for wi in range(w0, w1 + 1):
            word = self.words[wi]
            size = len(_squash(word.text))
            left = c0 / size if wi == w0 else 0.0  # a quote may start or end inside a word
            right = (c1 + 1) / size if wi == w1 else 1.0
            rects.append((word.x + word.w * left, word.y, word.x + word.w * right, word.y + word.h))
        x0, y0 = min(r[0] for r in rects), min(r[1] for r in rects)
        x1, y1 = max(r[2] for r in rects), max(r[3] for r in rects)
        return _Hit(page, x0, y0, x1 - x0, y1 - y0)


def _cost(hit: _Hit, anchor: _Hit) -> float:
    """Distance from the line's item code: same row or below it on the same page is cheapest."""
    dy = (hit.y + hit.h / 2) - (anchor.y + anchor.h / 2)
    row = dy if dy >= -anchor.h else 1 + abs(dy)  # values sit in or below the item's row
    return 10 * abs(hit.page - anchor.page) + row


def _choose(hits: list[_Hit], anchors: list[_Hit]) -> _Hit | None:
    """The occurrence nearest to an anchor (the line's item code); the first if none."""
    if not hits:
        return None
    if not anchors:
        return hits[0]
    return min(hits, key=lambda h: min(_cost(h, a) for a in anchors))


def _all_hits(texts: list[_PageText], quote: str) -> list[_Hit]:
    hits = []
    for n, text in enumerate(texts, 1):
        hits += text.hits(_squash(quote), n)
    return hits


def place_boxes(
    quotes: list[Quote], pages: list[list[OcrBox]], email_text: str
) -> tuple[list[Box], list[Quote]]:
    """A box for every quote found on a page; each quote says where it was found."""
    texts = [_PageText(words) for words in pages]
    found = {q.text: _all_hits(texts, q.text) for q in quotes}  # every quote is located
    anchors: dict[int | None, list[_Hit]] = {
        q.line: found[q.text] for q in quotes if q.field == "item" and q.line is not None
    }
    email = _squash(email_text)
    boxes, placed = [], []
    for quote in quotes:
        hit = _choose(found.get(quote.text, []), anchors.get(quote.line, []))
        if hit and quote.field in BOXED_FIELDS:  # a line reference is located, not boxed
            box = Box(**hit._asdict(), field=quote.field, line=quote.line, verified=quote.verified)
            boxes.append(box)
        in_email = _squash(quote.text) in email
        where = f"page {hit.page}" if hit else ("email" if in_email else NOT_FOUND)
        placed.append(quote.model_copy(update={"where": where}))
    return boxes, placed

"""Stage 1: read a case folder into a RawDocument. Never touches the ground truth."""

import io
import json
import threading
from collections.abc import Iterable
from datetime import date
from functools import cache
from math import cos, radians, sin
from pathlib import Path
from statistics import mean, median
from typing import Any, NamedTuple

import numpy as np
import pdfplumber
import structlog
from pdfplumber.utils.exceptions import PdfminerException
from PIL import Image
from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-untyped]

from poagent.config import Config, load_config
from poagent.models import RawDocument

log = structlog.get_logger()
_UPSCALE = 2  # OCR reads degraded 150 dpi scans better at twice the size (measured on dev twins)
IMAGE_EXT = (".png", ".jpg", ".jpeg")  # attachments read by OCR, like a scanned PDF
_OCR_FAILURES = (PdfminerException, OSError, ValueError, RuntimeError)
_PDFIUM = threading.Lock()  # pdfplumber renders with pypdfium2, which crashes if two threads render


@cache
def _ocr_engine() -> RapidOCR:
    return RapidOCR()


class _Box(NamedTuple):
    y: float  # vertical centre, after correcting the page skew
    x: float  # horizontal centre, after correcting the page skew
    height: float
    text: str


class OcrBox(NamedTuple):
    """One OCR text box: its text and its position as fractions of the page (0..1)."""

    text: str
    x: float
    y: float
    w: float
    h: float


def _skew(centres: np.ndarray[Any, Any], height: float) -> float:
    """Page tilt in radians: the angle (within 3 degrees) at which the text rows line up best."""
    best_angle, best_score = 0.0, -1.0
    for degrees in np.arange(-3.0, 3.01, 0.05):
        angle = radians(degrees)
        y = centres[:, 1] * cos(angle) - centres[:, 0] * sin(angle)
        gaps = (y[:, None] - y[None, :]) / height
        if (score := float(np.exp(-2 * gaps**2).sum())) > best_score:
            best_angle, best_score = angle, score
    return best_angle


def _row_order(found: list[Any]) -> list[list[int]]:
    """Indices of the OCR boxes per visual line, top to bottom and left to right.

    Scanned pages are slightly skewed, so box centres are first rotated back by the page tilt;
    otherwise the cells of one table row fall into different rows.
    """
    if not found:
        return []
    centres = np.array([[sum(p[0] for p in b) / 4, sum(p[1] for p in b) / 4] for b, _, _ in found])
    heights = [max(p[1] for p in b) - min(p[1] for p in b) for b, _, _ in found]
    tilt = _skew(centres, float(median(heights)))
    boxes = [
        (_Box(y * cos(tilt) - x * sin(tilt), x * cos(tilt) + y * sin(tilt), h, text), i)
        for i, ((x, y), h, (_, text, _)) in enumerate(zip(centres, heights, found, strict=True))
    ]
    rows: list[list[tuple[_Box, int]]] = []
    for box, i in sorted(boxes, key=lambda b: b[0].y):
        if rows and box.y - rows[-1][0][0].y <= 0.5 * min(box.height, rows[-1][0][0].height):
            rows[-1].append((box, i))
        else:
            rows.append([(box, i)])
    return [[i for _, i in sorted(row, key=lambda b: b[0].x)] for row in rows]


def _rows(found: list[Any]) -> list[str]:
    """Join OCR boxes that sit on one visual line (left to right), like a PDF text layer."""
    return [" ".join(found[i][1] for i in row) for row in _row_order(found)]


def _ocr_found(page: Image.Image) -> tuple[list[Any], tuple[int, int]]:
    """Raw OCR boxes of one page image, read at twice the size, and that size in pixels."""
    original = page.convert("RGB")
    size = (original.width * _UPSCALE, original.height * _UPSCALE)
    found, _ = _ocr_engine()(np.array(original.resize(size, Image.Resampling.LANCZOS)))
    return found or [], size


def ocr_boxes(page: Image.Image) -> list[OcrBox]:
    """The OCR text boxes of a page in the order the OCR text is built, as fractions of the page.

    Same engine, size and row order as `_ocr_images`, so the text matches what the pipeline read.
    """
    found, (width, height) = _ocr_found(page)
    boxes = []
    for row in _row_order(found):
        for i in row:
            xs, ys = [p[0] for p in found[i][0]], [p[1] for p in found[i][0]]
            x0, y0 = min(xs) / width, min(ys) / height
            boxes.append(OcrBox(found[i][1], x0, y0, max(xs) / width - x0, max(ys) / height - y0))
    return boxes


def _ocr_images(pages: Iterable[Image.Image]) -> tuple[str, float]:
    """OCR page images; returns the text and the mean box confidence."""
    lines: list[str] = []
    scores: list[float] = []
    for page in pages:
        found, _ = _ocr_found(page)
        lines += _rows(found)
        scores += [float(conf) for _, _, conf in found]
    if not scores:
        raise ValueError("OCR found no text")
    return "\n".join(lines), mean(scores)


def render_pdf(pdf_path: Path, dpi: int) -> list[Image.Image]:
    """Every page as an image; one render at a time across threads (pypdfium2 is not safe)."""
    with _PDFIUM, pdfplumber.open(pdf_path) as pdf:
        return [page.to_image(resolution=dpi).original for page in pdf.pages]


def page_images(pdf_path: Path, dpi: int) -> list[bytes]:
    """PNG bytes of every page, for the vision path of the model extractor."""
    images = []
    for page in render_pdf(pdf_path, dpi):
        buffer = io.BytesIO()
        page.save(buffer, format="PNG")
        images.append(buffer.getvalue())
    return images


def _read_pdf(pdf_path: Path, cfg: Config) -> dict[str, Any]:
    """Text layer if there is one, else OCR; anything unreadable is flagged for a human."""
    try:
        with pdfplumber.open(pdf_path) as pdf:
            text = "\n".join(page.extract_text() or "" for page in pdf.pages).strip()
        if text:
            return {"attachment_text": text, "attachment_source": "text_layer"}
        text, confidence = _ocr_images(render_pdf(pdf_path, cfg.ocr.scan_dpi))
    except _OCR_FAILURES as error:
        log.warning("attachment_unreadable", file=pdf_path.name, error=str(error)[:200])
        return {"attachment_unreadable": True, "attachment_source": "unreadable"}
    return _scan_fields(text, confidence, cfg)


def _read_image(path: Path, cfg: Config) -> dict[str, Any]:
    """A photo or screenshot of a confirmation: OCR it; unreadable ones are flagged for a human."""
    try:
        with Image.open(path) as image:
            text, confidence = _ocr_images([image])
    except (*_OCR_FAILURES, Image.DecompressionBombError) as error:
        log.warning("attachment_unreadable", file=path.name, error=str(error)[:200])
        return {"attachment_unreadable": True, "attachment_source": "unreadable"}
    return _scan_fields(text, confidence, cfg)


def _scan_fields(text: str, confidence: float, cfg: Config) -> dict[str, Any]:
    """OCR text with its confidence; below the configured minimum it goes to a human."""
    if confidence < cfg.ocr.min_confidence:
        return {
            "attachment_text": text,
            "attachment_unreadable": True,
            "attachment_source": "unreadable",
            "ocr_confidence": confidence,
        }
    return {"attachment_text": text, "attachment_source": "ocr", "ocr_confidence": confidence}


def _received_on(case_dir: Path) -> date | None:
    meta = case_dir / "meta.json"
    if not meta.exists():
        return None
    try:
        return date.fromisoformat(json.loads(meta.read_text())["received_on"])
    except (KeyError, ValueError, TypeError) as error:
        log.warning("bad_meta_json", case=case_dir.name, error=str(error))
        return None


def ingest_case(case_dir: Path, cfg: Config | None = None) -> RawDocument:
    """Read email.txt and the attachment (PDF text layer, OCR for scans, or attachment.txt)."""
    cfg = cfg or load_config()
    fields: dict[str, Any] = {}
    if (case_dir / "attachment.pdf").exists():
        fields = _read_pdf(case_dir / "attachment.pdf", cfg)
    elif image := next((p for e in IMAGE_EXT if (p := case_dir / f"attachment{e}").exists()), None):
        fields = _read_image(image, cfg)
    elif (case_dir / "attachment.txt").exists():
        text = (case_dir / "attachment.txt").read_text(encoding="utf-8")
        fields = {"attachment_text": text, "attachment_source": "text_layer"}
    return RawDocument(
        doc_id=case_dir.name,
        email_text=(case_dir / "email.txt").read_text(encoding="utf-8"),
        received_on=_received_on(case_dir),
        **({"attachment_text": ""} | fields),
    )

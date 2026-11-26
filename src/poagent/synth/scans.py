"""Turn a clean PDF into a believable office scan: image only, no text layer."""

from io import BytesIO

import numpy as np
import pypdfium2 as pdfium  # type: ignore[import-untyped]
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from poagent.config import Config

JPEG_QUALITY = 42  # fixed on purpose: same input, same bytes


def _degrade(page: Image.Image, rng: np.random.Generator) -> bytes:
    """Skew, blur, uneven light, sensor noise and a few specks, saved as a JPEG."""
    angle = float(rng.choice([-1, 1]) * rng.uniform(0.3, 0.9))
    img = page.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
    img = img.filter(ImageFilter.GaussianBlur(float(rng.uniform(0.5, 0.8))))
    pixels = np.asarray(img, dtype=np.float64)
    height, width = pixels.shape
    light = 1 - float(rng.uniform(0.04, 0.1)) * np.linspace(0, 1, height)[:, None]
    pixels = pixels * light * 0.97 + rng.normal(0, 6, pixels.shape)
    for _ in range(30):
        y, x = int(rng.integers(0, height - 3)), int(rng.integers(0, width - 3))
        pixels[y : y + 2, x : x + 2] = float(rng.uniform(60, 130))
    out = BytesIO()
    Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8)).save(
        out, "JPEG", quality=JPEG_QUALITY
    )
    return out.getvalue()


def rasterise(pdf: bytes, dpi: int) -> list[Image.Image]:
    """Every page of `pdf` as a grey image at `dpi`."""
    doc = pdfium.PdfDocument(pdf)
    return [doc[i].render(scale=dpi / 72).to_pil().convert("L") for i in range(len(doc))]


def scan_pdf(pdf: bytes, cfg: Config, seed: int) -> bytes:
    """An image-only PDF that looks like a scan of `pdf` (one JPEG per page)."""
    rng = np.random.default_rng(seed)
    buf = BytesIO()
    canvas = Canvas(buf, pagesize=A4, invariant=1, pageCompression=1)
    for page in rasterise(pdf, cfg.ocr.scan_dpi):
        canvas.drawImage(ImageReader(BytesIO(_degrade(page, rng))), 0, 0, *A4)
        canvas.showPage()
    canvas.save()
    return buf.getvalue()

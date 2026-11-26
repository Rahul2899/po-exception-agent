from io import BytesIO

import numpy as np
import pdfplumber
from synth_helpers import ROOT, config_for, pdf_text, squash
from test_synth_pdf import LINES, VALUES, doc

from poagent.synth.pdf import render_pdf
from poagent.synth.scans import rasterise, scan_pdf

CFG = config_for(ROOT / "data")
CLEAN = render_pdf("table", doc(lines=LINES * 2))


def test_scan_has_no_text_layer_and_same_page_count() -> None:
    scan = scan_pdf(CLEAN, CFG, seed=5)
    assert pdf_text(CLEAN).strip()
    assert pdf_text(scan).strip() == ""
    with pdfplumber.open(BytesIO(scan)) as a, pdfplumber.open(BytesIO(CLEAN)) as b:
        assert len(a.pages) == len(b.pages)


def test_scan_is_deterministic_and_seed_dependent() -> None:
    assert scan_pdf(CLEAN, CFG, 5) == scan_pdf(CLEAN, CFG, 5)
    assert scan_pdf(CLEAN, CFG, 5) != scan_pdf(CLEAN, CFG, 6)


def test_scan_is_noisy_but_stays_readable_size() -> None:
    page = rasterise(CLEAN, CFG.ocr.scan_dpi)[0]
    scanned = rasterise(scan_pdf(CLEAN, CFG, 5), CFG.ocr.scan_dpi)[0]
    assert scanned.size == page.size
    diff = np.abs(np.asarray(scanned, dtype=float) - np.asarray(page, dtype=float))
    assert diff.mean() > 1.0  # visibly degraded
    assert len(scan_pdf(CLEAN, CFG, 5)) < 250_000


def test_ocr_recovers_most_values() -> None:
    from rapidocr_onnxruntime import RapidOCR

    engine = RapidOCR()
    page = rasterise(scan_pdf(CLEAN, CFG, 5), CFG.ocr.scan_dpi)[0].convert("RGB")
    found, _ = engine(np.asarray(page))
    text = squash(" ".join(row[1] for row in found))
    hits = sum(squash(v) in text for v in VALUES)
    assert hits >= len(VALUES) * 0.75, (hits, text[:200])

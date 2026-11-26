"""Shared helpers for the synth tests: build the data once, read cases back."""

import re
from io import BytesIO
from pathlib import Path

import pdfplumber

from poagent.config import Config, load_config
from poagent.eval.truth import CaseTruth, load_truth
from poagent.models import PurchaseOrder
from poagent.synth.master import load_master

ROOT = Path(__file__).parents[2]
MASTER = load_master(ROOT / "data")
POS = [
    PurchaseOrder.model_validate_json(p.read_text())
    for p in sorted((ROOT / "data/pos").glob("*.json"))
]


def config_for(out: Path, **synth: int) -> Config:
    """The project config, writing below `out` (optionally with fewer documents)."""
    cfg = load_config(ROOT / "config.yaml")
    data = cfg.data.model_copy(update={"root": str(out)})
    return cfg.model_copy(update={"data": data, "synth": cfg.synth.model_copy(update=synth)})


def pdf_text(pdf: bytes) -> str:
    """The text layer of a PDF ('' for an image-only scan)."""
    with pdfplumber.open(BytesIO(pdf)) as doc:
        return "\n".join(page.extract_text() or "" for page in doc.pages)


def squash(text: str) -> str:
    """Remove all whitespace, as the verification step does."""
    return re.sub(r"\s+", "", text)


def load_case(folder: Path) -> tuple[CaseTruth, str, bytes | None]:
    """Truth, email text and attachment bytes of one case folder."""
    pdf = folder / "attachment.pdf"
    email = (folder / "email.txt").read_text()
    return load_truth(folder), email, pdf.read_bytes() if pdf.exists() else None

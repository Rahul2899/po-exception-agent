"""ingest.py: case folder to RawDocument (text layer, attachment.txt, OCR, failures)."""

import re
from pathlib import Path

import pytest
from reportlab.pdfgen import canvas

from poagent import ingest
from poagent.config import load_config
from poagent.ingest import ingest_case

BASE = Path(__file__).parents[2]
CFG = load_config(BASE / "config.yaml")
CASES = BASE / "data" / "cases"
SRC = BASE / "src" / "poagent"


def _case(tmp_path: Path, email: str = "Subject: x\n\nhello\n") -> Path:
    (tmp_path / "email.txt").write_text(email, encoding="utf-8")
    return tmp_path


def _text_pdf(path: Path, lines: list[str]) -> None:
    page = canvas.Canvas(str(path))
    for i, line in enumerate(lines):
        page.drawString(60, 780 - 20 * i, line)
    page.save()


def test_email_only(tmp_path: Path) -> None:
    doc = ingest_case(_case(tmp_path), CFG)
    assert doc.doc_id == tmp_path.name
    assert (doc.attachment_text, doc.attachment_source, doc.attachment_unreadable) == (
        "",
        "none",
        False,
    )


def test_pdf_text_layer_keeps_line_breaks(tmp_path: Path) -> None:
    case = _case(tmp_path)
    _text_pdf(case / "attachment.pdf", ["Pos. 1 AB-1001 10 kg", "Pos. 2 AB-1002 20 kg"])
    doc = ingest_case(case, CFG)
    assert doc.attachment_source == "text_layer"
    assert doc.attachment_text.splitlines() == ["Pos. 1 AB-1001 10 kg", "Pos. 2 AB-1002 20 kg"]


def test_attachment_txt_is_read_as_text_layer(tmp_path: Path) -> None:
    case = _case(tmp_path)
    (case / "attachment.txt").write_text("Pos. 1 | AB-1001\n", encoding="utf-8")
    doc = ingest_case(case, CFG)
    assert (doc.attachment_text, doc.attachment_source) == ("Pos. 1 | AB-1001\n", "text_layer")


@pytest.mark.parametrize(
    ("meta", "expected"),
    [
        ('{"received_on": "2027-03-02"}', "2027-03-02"),
        ('{"received_on": "yesterday"}', None),
        ("{}", None),
    ],
)
def test_received_on_comes_only_from_meta_json(
    tmp_path: Path, meta: str, expected: str | None
) -> None:
    case = _case(tmp_path)
    (case / "meta.json").write_text(meta)
    got = ingest_case(case, CFG).received_on
    assert (got.isoformat() if got else None) == expected


def test_scanned_pdf_is_read_by_ocr() -> None:
    doc = ingest_case(CASES / "dev" / "002_s07_scan", CFG)
    assert doc.attachment_source == "ocr" and not doc.attachment_unreadable
    assert doc.ocr_confidence is not None and doc.ocr_confidence >= CFG.ocr.min_confidence
    squashed = re.sub(r"\s+", "", doc.attachment_text)
    assert "VK-1002" in squashed and "4600000001" in squashed


def test_ocr_cells_of_one_table_row_end_up_on_one_line() -> None:
    lines = ingest_case(CASES / "dev" / "169_s05_scan", CFG).attachment_text.splitlines()
    row = next(line for line in lines if "AM-1008" in line)
    assert "4250" in row and "20.05.2027" in row  # position, code, quantity and date together


def test_rows_undo_a_page_skew() -> None:
    def box(x: float, y: float) -> list[list[float]]:
        return [[x, y], [x + 40, y], [x + 40, y + 10], [x, y + 10]]

    # a page tilted so that the right-hand cell sits 12 px lower than the left-hand one
    cells = [
        ("left", 0, 0),
        ("right", 400, 12),
        ("next", 0, 30),
        ("line", 400, 42),
        ("third", 0, 60),
        ("row", 400, 72),
    ]
    found = [(box(x, y), text, 0.9) for text, x, y in cells]
    assert ingest._rows(found) == ["left right", "next line", "third row"]


def test_low_ocr_confidence_is_unreadable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = _case(tmp_path)
    (case / "attachment.pdf").write_bytes(
        (CASES / "dev" / "002_s07_scan" / "attachment.pdf").read_bytes()
    )
    monkeypatch.setattr(
        ingest, "_ocr_images", lambda pages: ("blurry", CFG.ocr.min_confidence - 0.1)
    )
    doc = ingest_case(case, CFG)
    assert doc.attachment_unreadable and doc.attachment_source == "unreadable"
    assert doc.ocr_confidence == pytest.approx(CFG.ocr.min_confidence - 0.1)


def test_ocr_failure_is_unreadable_not_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _case(tmp_path)
    (case / "attachment.pdf").write_bytes(
        (CASES / "dev" / "002_s07_scan" / "attachment.pdf").read_bytes()
    )

    def fail(pages: object) -> tuple[str, float]:
        raise ValueError("OCR found no text")

    monkeypatch.setattr(ingest, "_ocr_images", fail)
    assert ingest_case(case, CFG).attachment_unreadable


def test_corrupt_pdf_is_unreadable_not_a_crash(tmp_path: Path) -> None:
    case = _case(tmp_path)
    (case / "attachment.pdf").write_text("this is not a pdf")
    doc = ingest_case(case, CFG)
    assert doc.attachment_unreadable and doc.attachment_source == "unreadable"


def test_page_images_are_png(tmp_path: Path) -> None:
    images = ingest.page_images(CASES / "dev" / "002_s07_scan" / "attachment.pdf", 72)
    assert len(images) == 1 and images[0].startswith(b"\x89PNG")


def test_ingest_never_reads_the_ground_truth(tmp_path: Path) -> None:
    case = _case(tmp_path)
    (case / "truth.json").write_text("{ this would not even parse")
    assert ingest_case(case, CFG).email_text.startswith("Subject")


def test_no_pipeline_module_references_the_ground_truth() -> None:
    skipped = {"eval", "synth", "api"}
    offenders = []
    for path in SRC.rglob("*.py"):
        parts = path.relative_to(SRC).parts
        if parts[0] in skipped or path.name == "export.py":
            continue
        text = path.read_text()
        if "truth.json" in text or "load_truth" in text:  # reading, not the CaseTruth type
            offenders.append(str(path.relative_to(SRC)))
    assert offenders == []


def test_meta_json_is_the_only_extra_file_read() -> None:
    reads = {m for m in re.findall(r'"(\w+\.(?:json|txt|pdf))"', (SRC / "ingest.py").read_text())}
    assert reads <= {"email.txt", "attachment.pdf", "attachment.txt", "meta.json"}

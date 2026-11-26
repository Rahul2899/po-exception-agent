from pathlib import Path

import pytest

from poagent.eval.truth import load_truth
from poagent.models import PurchaseOrder, Route

ROOT = Path(__file__).parents[2] / "data"
CASES = sorted(p for p in (ROOT / "cases" / "golden").iterdir() if p.is_dir())
STRICTNESS = {Route.AUTO_ACCEPT: 0, Route.BUYER_REVIEW: 1, Route.ASK_SUPPLIER: 2}


def document_text(case: Path) -> str:
    text = (case / "email.txt").read_text()
    if (attachment := case / "attachment.txt").exists():  # stands in for a PDF's text layer
        text += "\n" + attachment.read_text()
    return text


def load_po(case: Path, po_number: str | None) -> PurchaseOrder:
    """A case may carry its own po.json; otherwise the PO comes from data/pos."""
    own = case / "po.json"
    return PurchaseOrder.model_validate_json(
        (own if own.exists() else ROOT / "pos" / f"{po_number}.json").read_text()
    )


def test_golden_cases_exist() -> None:
    assert len(CASES) == 20


@pytest.mark.parametrize("case", CASES, ids=lambda p: p.name)
def test_case_is_consistent(case: Path) -> None:
    truth = load_truth(case)
    text = document_text(case)
    assert truth.po_number in text
    assert all(v in text for line in truth.lines for v in line.raw.values())
    assert truth.route == max((line.route for line in truth.lines), key=STRICTNESS.get)


@pytest.mark.parametrize("case", CASES, ids=lambda p: p.name)
def test_case_agrees_with_its_po(case: Path) -> None:
    truth = load_truth(case)
    if not truth.po_found:
        pytest.skip("PO deliberately unknown")
    po = load_po(case, truth.po_number)
    assert po.po_number == truth.po_number
    assert all(
        line.po_line_no in {x.line_no for x in po.lines} for line in truth.lines if line.po_line_no
    )

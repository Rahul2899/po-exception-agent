"""Tiny bundle objects shared by the API and export tests (no pipeline needed)."""

from pathlib import Path

from poagent.bundle import CaseMeta, DemoCase, DemoIndex
from poagent.eval.truth import CaseTruth
from poagent.models import CaseRun, DocumentDecision, RawDocument, Route

CONFIG = Path(__file__).parents[2] / "config.yaml"


def make_run(case_id: str, route: Route = Route.BUYER_REVIEW, source: str = "none") -> CaseRun:
    return CaseRun(
        case_id=case_id,
        extractor="mock",
        mode="replay",
        document=RawDocument(
            doc_id=case_id,
            email_text="Bestellung 4500000001",
            attachment_text="",
            attachment_source=source,  # type: ignore[arg-type]
        ),
        po=None,
        extract=None,
        normalised=[],
        matches=[],
        stages=[],
        decision=DocumentDecision(
            doc_id=case_id,
            po_number=None,
            line_decisions=[],
            route=route,
            confidence=0.5,
            supplier_email_draft=None,
        ),
    )


def make_truth(route: Route = Route.BUYER_REVIEW) -> CaseTruth:
    return CaseTruth(
        note="a test case",
        po_number="4500000001",
        lines=[],
        route=route,
        supplier_id="S01",
        title="Test case",
    )


def write_bundle(root: Path, ids: list[str]) -> None:
    """Write index.json and one case file per id."""
    meta = [
        CaseMeta(
            id=i,
            title=i,
            description="d",
            tags=["t"],
            source="golden",
            supplier_name="S",
            po_number=None,
            language="de",
            layout=None,
            expected_route=Route.BUYER_REVIEW,
            attachment=None,
        )
        for i in ids
    ]
    (root / "cases").mkdir(parents=True, exist_ok=True)
    (root / "index.json").write_text(
        DemoIndex(generated_at="2027-01-01", extractor="mock", cases=meta).model_dump_json()
    )
    for m in meta:
        case = DemoCase(
            meta=m, run=make_run(m.id), truth=make_truth(), verdict="correct", attachment_url=None
        )
        (root / "cases" / f"{m.id}.json").write_text(case.model_dump_json())

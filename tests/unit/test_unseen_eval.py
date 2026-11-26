"""Tests for the unseen free-form benchmark fixtures and evaluation runner (no network)."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from poagent.config import load_config
from poagent.eval.truth import load_truth
from poagent.eval.unseen import evaluate_unseen, render_unseen_markdown
from poagent.llm import LLMReply
from poagent.models import (
    ConfirmationExtract,
    ConfirmationLine,
    Evidence,
    ExtractedField,
    PurchaseOrder,
)

BASE = Path(__file__).parents[2]
UNSEEN = BASE / "data" / "cases" / "unseen"


def test_unseen_fixtures_are_valid_and_quotes_are_verbatim() -> None:
    cases = sorted(p for p in UNSEEN.iterdir() if p.is_dir())
    assert len(cases) == 20
    for case in cases:
        po = PurchaseOrder.model_validate_json((case / "po.json").read_text(encoding="utf-8"))
        email = (case / "email.txt").read_text(encoding="utf-8")
        truth = load_truth(case)
        assert truth.po_number == po.po_number
        assert po.po_number in email
        for line in truth.lines:
            for field, raw in line.raw.items():
                assert raw in email, f"{case.name}: raw[{field}]={raw!r} missing from email"


class _FakeClient:
    """Deterministic fake LLM returning a minimal clean extract for one test case."""

    def complete(
        self,
        model: str,
        system: str,
        user: str,
        *,
        json_schema: dict[str, Any] | None = None,
        images: Sequence[bytes] = (),
    ) -> LLMReply:
        _ = (model, system, json_schema, images)
        po_line = "4910000001"
        extract = ConfirmationExtract(
            doc_id="u01_clean_prose_en",
            po_number=ExtractedField(value=po_line, evidence=Evidence(quote=po_line)),
            supplier_name=ExtractedField(
                value="Zuiderzee Packaging B.V.",
                evidence=Evidence(quote="Zuiderzee Packaging B.V."),
            ),
            confirmation_date=ExtractedField(
                value="2 Mar 2027", evidence=Evidence(quote="2 Mar 2027")
            ),
            language="en",
            lines=[
                ConfirmationLine(
                    supplier_item_code=ExtractedField(value=None, evidence=None),
                    description=ExtractedField(
                        value="Carton 400x300x200 mm",
                        evidence=Evidence(quote="Carton 400x300x200 mm"),
                    ),
                    quantity=ExtractedField(value="2,000", evidence=Evidence(quote="2,000 pcs")),
                    unit=ExtractedField(value="pcs", evidence=Evidence(quote="2,000 pcs")),
                    unit_price=ExtractedField(value="0.85", evidence=Evidence(quote="EUR 0.85")),
                    currency=ExtractedField(value="EUR", evidence=Evidence(quote="EUR 0.85")),
                    delivery_date=ExtractedField(
                        value="24 March 2027", evidence=Evidence(quote="24 March 2027")
                    ),
                    split_deliveries=[],
                    po_line_ref=ExtractedField(value=None, evidence=None),
                )
            ],
            notes=[],
        )
        return LLMReply(text=extract.model_dump_json(), cost_usd=0.0, ms=42.0, cached=False)


def test_evaluate_unseen_and_markdown_rendering(tmp_path: Path) -> None:
    src_case = UNSEEN / "u01_clean_prose_en"
    dst_case = tmp_path / "cases" / "unseen" / "u01_clean_prose_en"
    dst_case.mkdir(parents=True)
    for name in ("po.json", "email.txt", "truth.json"):
        (dst_case / name).write_text(
            (src_case / name).read_text(encoding="utf-8"), encoding="utf-8"
        )
    master_dst = tmp_path / "master"
    master_dst.mkdir()
    for csv in (BASE / "data" / "master").glob("*.csv"):
        (master_dst / csv.name).write_text(csv.read_text(encoding="utf-8"), encoding="utf-8")

    cfg = load_config(BASE / "config.yaml")
    cfg.data.root = str(tmp_path)
    report = evaluate_unseen(
        cfg,
        _FakeClient(),
        root=tmp_path,
        primary_model="fake/a",
        secondary_model="fake/b",
        workers=1,
    )
    assert report.n_docs == 1
    assert [r.id for r in report.rows] == ["rule", "llm_raw", "llm_guarded", "two_pass_guarded"]
    by_id = {r.id: r for r in report.rows}
    assert by_id["rule"].route_accuracy.k == 0  # regex fails on unseen prose
    assert by_id["two_pass_guarded"].route_accuracy.k == 1
    md = render_unseen_markdown(report)
    assert "# Unseen free-form LLM evaluation" in md
    assert "95% CI" in md

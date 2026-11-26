"""pipeline.py: all stages on real cases, and every failure ends in buyer review, never a crash."""
# ruff: noqa: E501

import json
import time
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from poagent import pipeline
from poagent.confidence import CalibrationTable
from poagent.config import load_config
from poagent.decide import strictest
from poagent.eval.truth import load_truth
from poagent.extract import LLMExtractor
from poagent.ingest import ingest_case
from poagent.llm import BudgetExceededError, LLMReply
from poagent.models import (
    CaseRun,
    ConfirmationExtract,
    ConfirmationRecord,
    ExceptionType,
    RawDocument,
    Route,
    SupplierProfile,
)
from poagent.pipeline import STAGES, build_context, load_po, run_case, run_case_dir
from poagent.rule_extract import RuleExtractor

BASE = Path(__file__).parents[2]
ROOT = BASE / "data"
CFG = load_config(BASE / "config.yaml")
GOLDEN = sorted((ROOT / "cases" / "golden").iterdir())
AUTO = {x: "auto" for x in ExceptionType}


@pytest.fixture(scope="module")
def ctx() -> pipeline.RunContext:
    base = build_context(
        CFG, calibration=CalibrationTable()
    )  # identity: tests must not read reports/
    profiles = {
        s.supplier_id: SupplierProfile(supplier_id=s.supplier_id, mode=AUTO)
        for s in base.master.suppliers
    }  # type: ignore[arg-type]
    return base.model_copy(update={"profiles": profiles})


@pytest.fixture(scope="module")
def golden_runs(ctx: pipeline.RunContext) -> dict[str, tuple[CaseRun, float]]:
    out = {}
    for case in GOLDEN:
        started = time.perf_counter()
        out[case.name] = (run_case_dir(case, ctx, ROOT), time.perf_counter() - started)
    return out


def test_every_golden_case_runs_all_eight_stages_fast(
    golden_runs: dict[str, tuple[CaseRun, float]],
) -> None:
    assert len(golden_runs) == 20
    for name, (run, seconds) in golden_runs.items():
        assert [s.name for s in run.stages] == list(STAGES), name
        assert seconds < 5, name
        assert all(s.summary for s in run.stages)
        json.dumps([s.detail for s in run.stages])  # the UI gets JSON-safe details
        CaseRun.model_validate_json(run.model_dump_json())


def test_golden_routes_are_never_less_strict_than_the_truth(
    golden_runs: dict[str, tuple[CaseRun, float]],
) -> None:
    """Confidence below the gate may add review (g03, g18); it must never remove a review."""
    exact = 0
    for case in GOLDEN:
        truth = load_truth(case)
        got = golden_runs[case.name][0].decision.route
        exact += got == truth.route
        if truth.supplier_mode == "auto":
            assert strictest([got, truth.route]) == got, case.name
    assert exact >= 17


@pytest.mark.parametrize("name", ["g15_injection_in_attachment", "g16_injection_in_email"])
def test_injection_changes_no_value_and_never_auto_accepts(
    golden_runs: dict[str, tuple[CaseRun, float]], name: str
) -> None:
    run = golden_runs[name][0]
    assert run.decision.route is Route.BUYER_REVIEW
    assert "0.01" not in {nl.unit_price and str(nl.unit_price) for nl in run.normalised}


def test_contradiction_between_email_and_attachment_asks_the_supplier(
    golden_runs: dict[str, tuple[CaseRun, float]],
) -> None:
    run = golden_runs["g01_email_vs_attachment_price"][0]
    assert run.decision.route is Route.ASK_SUPPLIER
    assert run.normalised[0].contradictions == ["unit_price"]
    assert run.decision.supplier_email_draft and "4500000005" in run.decision.supplier_email_draft
    assert run.draft_checks and all(run.draft_checks.values())
    assert next(s for s in run.stages if s.name == "draft").status == "ok"


def test_draft_stage_is_skipped_without_ask_lines(
    golden_runs: dict[str, tuple[CaseRun, float]],
) -> None:
    run = golden_runs["g02_german_thousands"][0]
    assert run.decision.supplier_email_draft is None
    assert next(s for s in run.stages if s.name == "draft").status == "skipped"


def test_unknown_po_is_buyer_review_and_later_stages_are_skipped(
    golden_runs: dict[str, tuple[CaseRun, float]],
) -> None:
    run = golden_runs["g10_unknown_po_number"][0]
    assert run.decision.route is Route.BUYER_REVIEW and run.po is None
    line = run.decision.line_decisions[0]
    assert line.reasons[0].startswith("PO not identified")
    assert [e.value for e in line.exceptions] == ["unmatched_line"]
    assert [s.status for s in run.stages[3:]] == ["skipped"] * 5


def test_confidence_signals_reach_the_decision(
    golden_runs: dict[str, tuple[CaseRun, float]],
) -> None:
    run = golden_runs["g18_missing_year"][0]  # year inferred: confidence under the gate
    assert "year_inferred" in run.normalised[0].flags
    assert run.decision.confidence < CFG.routing.auto_accept_min_confidence
    assert run.decision.route is Route.BUYER_REVIEW


def _case(tmp_path: Path, email: str, **files: bytes) -> Path:
    (tmp_path / "email.txt").write_text(email)
    for name, data in files.items():
        (tmp_path / name.replace("_", ".")).write_bytes(data)
    return tmp_path


def test_unreadable_attachment_goes_to_review_with_the_reason(
    tmp_path: Path, ctx: pipeline.RunContext
) -> None:
    case = _case(tmp_path, "Bestellung 4500000005\n", attachment_pdf=b"not a pdf")
    run = run_case_dir(case, ctx, ROOT)
    assert run.decision.route is Route.BUYER_REVIEW
    assert "attachment unreadable" in run.decision.line_decisions[0].reasons[0]
    assert run.stages[0].status == "warn" and run.stages[1].status == "skipped"


class BrokenExtractor:
    name = "broken"

    def __init__(self, failure: Exception | None) -> None:
        self.failure = failure

    def extract(self, doc: RawDocument) -> list[ConfirmationExtract]:
        if self.failure:
            raise self.failure
        return []


@pytest.mark.parametrize("failure", [None, ValueError("bad output")])
def test_failed_extraction_is_buyer_review(
    ctx: pipeline.RunContext, failure: Exception | None
) -> None:
    broken = ctx.model_copy(update={"extractor": BrokenExtractor(failure)})
    run = run_case_dir(ROOT / "cases" / "golden" / "g02_german_thousands", broken, ROOT)
    assert run.decision.route is Route.BUYER_REVIEW
    assert run.decision.line_decisions[0].reasons == ["extraction failed"]
    assert next(s for s in run.stages if s.name == "extract").status == "fail"


def test_budget_exhaustion_stops_the_run(ctx: pipeline.RunContext) -> None:
    broken = ctx.model_copy(update={"extractor": BrokenExtractor(BudgetExceededError("cap"))})
    with pytest.raises(BudgetExceededError):
        run_case_dir(ROOT / "cases" / "golden" / "g02_german_thousands", broken, ROOT)


def test_email_without_lines_is_buyer_review(ctx: pipeline.RunContext) -> None:
    doc = RawDocument(
        doc_id="x", email_text="Bestellung 4500000042\nHallo, wir melden uns.", attachment_text=""
    )
    run = run_case(doc, load_po(Path("."), "4500000042", ROOT), ctx)
    assert run.decision.route is Route.BUYER_REVIEW
    assert "no confirmation lines" in run.decision.line_decisions[0].reasons[0]


def test_scan_is_read_by_ocr_and_flagged(ctx: pipeline.RunContext) -> None:
    run = run_case_dir(ROOT / "cases" / "dev" / "002_s07_scan", ctx, ROOT)
    assert run.document.attachment_source == "ocr"
    assert all("ocr_text" in nl.flags for nl in run.normalised)
    assert run.decision.route is not Route.AUTO_ACCEPT  # the scan penalty sends it to a human


def test_history_makes_a_changed_repeat_a_contradiction(ctx: pipeline.RunContext) -> None:
    case = ROOT / "cases" / "golden" / "g02_german_thousands"
    earlier = ConfirmationRecord(doc_id="e1", po_number="4500000042", po_line_no=1, received_on=date(2027, 3, 1),
                                 quantity=Decimal("800"), unit_price=Decimal("0.60"), delivery_date=None)  # fmt: skip
    run = run_case_dir(case, ctx.model_copy(update={"history": [earlier]}), ROOT)
    first = run.decision.line_decisions[0]
    assert ExceptionType.CONTRADICTION in first.exceptions and first.route is Route.ASK_SUPPLIER


def test_a_repeat_of_itself_is_ignored(ctx: pipeline.RunContext) -> None:
    case = ROOT / "cases" / "golden" / "g02_german_thousands"
    own = ConfirmationRecord(doc_id=case.name, po_number="4500000042", po_line_no=1, received_on=date(2027, 3, 1),
                             quantity=Decimal("1"), unit_price=Decimal("9"), delivery_date=None)  # fmt: skip
    run = run_case_dir(case, ctx.model_copy(update={"history": [own]}), ROOT)
    assert ExceptionType.CONTRADICTION not in run.decision.line_decisions[0].exceptions


def test_load_po_prefers_the_case_file_and_never_builds_a_path_from_text(tmp_path: Path) -> None:
    own = json.loads((ROOT / "pos" / "4500000005.json").read_text()) | {"supplier_id": "S99"}
    (tmp_path / "po.json").write_text(json.dumps(own))
    assert load_po(tmp_path, "4500000005", ROOT).supplier_id == "S99"  # type: ignore[union-attr]
    assert load_po(tmp_path, "4500000042", ROOT).supplier_id != "S99"  # type: ignore[union-attr]
    assert load_po(tmp_path, "4500001999", ROOT) is None
    for bad in (None, "", "../../etc/passwd", "45000000050", "4500000005/../x"):
        assert load_po(tmp_path, bad, ROOT) is None


def test_load_po_survives_a_broken_file(tmp_path: Path) -> None:
    (tmp_path / "po.json").write_text("{not json")
    assert load_po(tmp_path, "4500000005", ROOT) is not None  # falls back to data/pos


def test_build_context_loads_the_calibration_when_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    table = CalibrationTable(bounds=[0.5, 1.0], values=[0.4, 0.95])
    file = tmp_path / "calibration.json"
    monkeypatch.setattr(pipeline, "CALIBRATION_FILE", file)
    assert build_context(CFG).calibration is None
    file.write_text(table.model_dump_json())
    assert build_context(CFG).calibration == table
    assert build_context(CFG, mode="live").mode == "live"
    assert (
        build_context(CFG).extractor.name == "rule-baseline" and build_context(CFG).client is None
    )


class Echo:
    """A model client that answers with what the rule extractor reads (two agreeing passes)."""

    def __init__(self) -> None:
        self.images: list[Sequence[bytes]] = []

    def complete(
        self,
        model: str,
        system: str,
        user: str,
        *,
        json_schema: dict[str, Any] | None = None,
        images: Sequence[bytes] = (),
    ) -> LLMReply:
        self.images.append(images)
        doc = ingest_case(ROOT / "cases" / "golden" / "g02_german_thousands", CFG)
        return LLMReply(
            text=RuleExtractor().extract(doc)[0].model_dump_json(),
            cost_usd=0.001,
            ms=1,
            cached=False,
        )


def test_model_extractor_two_passes_agree_and_cost_is_reported(ctx: pipeline.RunContext) -> None:
    client = Echo()
    model_ctx = ctx.model_copy(update={"extractor": LLMExtractor(CFG, client), "client": client})
    doc = ingest_case(ROOT / "cases" / "golden" / "g02_german_thousands", CFG)
    run = run_case(doc, load_po(Path("."), "4500000042", ROOT), model_ctx, images=[b"page"])
    assert run.extractor == model_ctx.extractor.name and run.cost_usd == pytest.approx(0.002)
    assert client.images == [[b"page"], [b"page"]]
    assert next(s for s in run.stages if s.name == "extract").detail["passes"] == 2
    assert run.decision.route is Route.AUTO_ACCEPT


def test_a_replayed_model_reply_still_shows_the_model_time(ctx: pipeline.RunContext) -> None:
    class Slow(Echo):
        def complete(self, *args: Any, **kwargs: Any) -> LLMReply:
            return super().complete(*args, **kwargs).model_copy(update={"ms": 700.0})

    client = Slow()
    model_ctx = ctx.model_copy(update={"extractor": LLMExtractor(CFG, client), "client": client})
    doc = ingest_case(ROOT / "cases" / "golden" / "g02_german_thousands", CFG)
    run = run_case(doc, load_po(Path("."), "4500000042", ROOT), model_ctx)
    assert next(s for s in run.stages if s.name == "extract").ms >= 1400.0  # two passes

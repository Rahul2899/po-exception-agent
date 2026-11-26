"""Regression tests for the code-review fixes (NOTES_I.md). Each one fails on the old code."""

# ruff: noqa: E501
import threading
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import openai
import pytest
from PIL import Image
from test_decide import CFG as DECIDE_CFG
from test_decide import PO, decide, line
from test_llm import FakeOpenAI, _limit, _reply, _response, make
from test_normalise import make_line, norm
from test_pipeline import AUTO, ROOT, Echo
from typer.testing import CliRunner

from poagent import cli, pipeline
from poagent.confidence import CalibrationTable
from poagent.config import Config, load_config
from poagent.decide import DecideContext
from poagent.extract import LLMExtractor
from poagent.ingest import ingest_case
from poagent.llm import BudgetExceededError, LLMError, LLMReply
from poagent.models import (
    ConfirmationExtract,
    Evidence,
    ExceptionType,
    ExtractedField,
    RawDocument,
    Route,
    SupplierProfile,
)
from poagent.normalise import parse_date
from poagent.pipeline import load_po, run_case
from poagent.rule_extract import RuleExtractor
from poagent.verify import verify_extract

BASE = Path(__file__).parents[2]
CFG = load_config(BASE / "config.yaml")
G02 = ROOT / "cases" / "golden" / "g02_german_thousands"
PO_42 = load_po(Path("."), "4500000042", ROOT)
GATE = CFG.routing.auto_accept_min_confidence


@pytest.fixture(scope="module")
def ctx() -> pipeline.RunContext:
    base = pipeline.build_context(CFG, calibration=CalibrationTable())  # identity calibration
    modes = {
        s.supplier_id: SupplierProfile(supplier_id=s.supplier_id, mode=AUTO)  # type: ignore[arg-type]
        for s in base.master.suppliers
    }
    return base.model_copy(update={"profiles": modes})


def route_and_reasons(run: Any) -> tuple[Route, list[str]]:
    return run.decision.route, [r for d in run.decision.line_decisions for r in d.reasons]


# ---- H1: a missing second pass cannot auto-accept ------------------------------------------
def test_h1_second_pass_failure_blocks_auto_accept(ctx: pipeline.RunContext) -> None:
    class SecondFails(Echo):
        def complete(self, model: str, *args: Any, **kwargs: Any) -> LLMReply:
            if model == CFG.models.extract_secondary:
                raise LLMError("model down")
            return super().complete(model, *args, **kwargs)

    client = SecondFails()
    model_ctx = ctx.model_copy(update={"extractor": LLMExtractor(CFG, client), "client": client})
    run = run_case(ingest_case(G02, CFG), PO_42, model_ctx)
    route, reasons = route_and_reasons(run)
    assert route is Route.BUYER_REVIEW
    assert any("Second pass missing" in r for r in reasons)
    assert max(d.confidence for d in run.decision.line_decisions) < GATE


def test_h1_the_rule_extractor_is_one_pass_by_design(ctx: pipeline.RunContext) -> None:
    run = run_case(ingest_case(G02, CFG), PO_42, ctx)
    assert run.decision.route is Route.AUTO_ACCEPT


# ---- H2: every API error becomes an LLMError -------------------------------------------------
@pytest.mark.parametrize(
    ("error", "status"),
    [
        (openai.AuthenticationError, 401),
        (openai.PermissionDeniedError, 403),
        (openai.NotFoundError, 404),
        (openai.UnprocessableEntityError, 422),
    ],
)
def test_h2_client_errors_are_llm_errors(
    tmp_path: Path, error: type[openai.APIStatusError], status: int
) -> None:
    boom = error("no", response=_response(status), body=None)
    with pytest.raises(LLMError):
        make(_cfg(tmp_path), FakeOpenAI(boom)).complete("m", "s", "u")


@pytest.mark.parametrize(("status", "kind"), [(402, BudgetExceededError), (418, LLMError)])
def test_h2_other_status_errors(tmp_path: Path, status: int, kind: type) -> None:
    boom = openai.APIStatusError("x", response=_response(status), body=None)
    with pytest.raises(kind):
        make(_cfg(tmp_path), FakeOpenAI(boom)).complete("m", "s", "u")


def test_h2_a_failing_service_routes_to_review_not_a_crash(
    ctx: pipeline.RunContext, tmp_path: Path
) -> None:
    client = make(
        _cfg(tmp_path),
        FakeOpenAI(*[openai.AuthenticationError("k", response=_response(401), body=None)] * 2),
    )
    model_ctx = ctx.model_copy(update={"extractor": LLMExtractor(CFG, client), "client": client})
    run = pipeline.run_case_dir(G02, model_ctx, ROOT)
    assert run.decision.route is Route.BUYER_REVIEW


def _cfg(tmp_path: Path) -> Config:
    llm = CFG.llm.model_copy(update={"cache_dir": str(tmp_path / "cache"), "min_interval_s": 0.0})
    return CFG.model_copy(update={"llm": llm})


# ---- H3: an uploaded image is read by OCR, never silently ignored ---------------------------
def test_h3_png_attachment_is_read_by_ocr(tmp_path: Path) -> None:
    import pdfplumber

    (tmp_path / "email.txt").write_text("Bestellung 4500000042\n")
    scan = ROOT / "cases" / "dev" / "002_s07_scan" / "attachment.pdf"
    with pdfplumber.open(scan) as pdf:
        pdf.pages[0].to_image(resolution=150).original.save(tmp_path / "attachment.png")
    doc = ingest_case(tmp_path, CFG)
    assert doc.attachment_source == "ocr" and "Rotterdam" in doc.attachment_text


def test_h3_unreadable_image_is_flagged_not_ok(tmp_path: Path) -> None:
    (tmp_path / "email.txt").write_text("hi")
    Image.new("RGB", (40, 40), "white").save(tmp_path / "attachment.jpg")
    assert ingest_case(tmp_path, CFG).attachment_unreadable
    (tmp_path / "attachment.jpg").write_bytes(b"not an image")
    assert ingest_case(tmp_path, CFG).attachment_unreadable


# ---- H4: a numeric date beats a stray month word --------------------------------------------
def _date(raw: str) -> Any:
    return parse_date(raw, po_date=date(2027, 3, 1), locale="dmy", kw_weekday="friday")


@pytest.mark.parametrize(
    ("raw", "value", "flags"),
    [
        ("Delivery may vary: 12.04.2027", date(2027, 4, 12), []),
        ("12.04.2027 (mar)", date(2027, 4, 12), []),
        ("12. April 2027", date(2027, 4, 12), []),
        ("12th of April 2027", date(2027, 4, 12), []),
        ("12. April 2027, 10.30 Uhr", date(2027, 4, 12), []),
        ("12.04.2027 / 12. Mai 2027", date(2027, 4, 12), ["format_ambiguous"]),
    ],
)
def test_h4_numeric_date_first(raw: str, value: date, flags: list[str]) -> None:
    found = _date(raw)
    assert (found.value, found.flags) == (value, flags)


# ---- M1: a currency written in the price text is read ---------------------------------------
@pytest.mark.parametrize(
    ("price", "code"),
    [
        ("USD 12.50", "USD"),
        ("$12.50", "USD"),
        ("12,50 CHF je kg", "CHF"),
        ("12,50 EUR/PCE", "EUR"),
        ("12,50 PCE", None),
    ],
)
def test_m1_currency_in_the_price_text(price: str, code: str | None) -> None:
    assert norm(make_line(unit_price=price)).currency == code


def test_m1_foreign_currency_and_unknown_currency_cannot_auto_accept() -> None:
    assert decide(line(currency="USD")).route is Route.BUYER_REVIEW
    unknown = decide(line(currency=None, flags=["unknown_currency"]))
    assert unknown.route is Route.BUYER_REVIEW and "currency" in unknown.reasons[0].lower()


# ---- M2: a bare short number is not evidence -------------------------------------------------
def _quantity_extract(value: str, quote: str) -> ConfirmationExtract:
    empty = ExtractedField(value=None, evidence=None)
    row = make_line(quantity=value).model_copy(
        update={"quantity": ExtractedField(value=value, evidence=Evidence(quote=quote))}
    )
    return ConfirmationExtract(
        doc_id="x",
        po_number=empty,
        supplier_name=empty,
        confirmation_date=empty,
        language="de",
        lines=[row],
        notes=[],
    )


@pytest.mark.parametrize(
    ("text", "quote", "verified"),
    [
        ("Tel 5 5 Menge 7", "5", False),
        ("Menge 5", "5", True),
        ("Menge 5 kg", "5 kg", True),
        ("Tel 5 5", "5 5", True),
        ("Menge 4400", "4400", True),
    ],
)
def test_m2_bare_short_quote_must_be_unique(text: str, quote: str, verified: bool) -> None:
    value = quote.split()[0]
    found = verify_extract(_quantity_extract(value, quote), text).lines[0].quantity
    assert found.evidence is not None and found.evidence.verified is verified


def test_m2_the_old_rule_verified_the_probe() -> None:
    old = verify_extract(_quantity_extract("5", "5"), "Tel 5 5", min_quote=0)
    assert old.lines[0].quantity.evidence.verified  # type: ignore[union-attr]


# ---- M3: PO number and supplier identity ----------------------------------------------------
G02_EMAIL = (G02 / "email.txt").read_text()


def _run(ctx: pipeline.RunContext, email: str, **update: Any) -> Any:
    doc = RawDocument(doc_id="t", email_text=email, attachment_text="")
    return pipeline._run(
        doc, lambda n: load_po(Path("."), n, ROOT), ctx.model_copy(update=update), (), 0.0
    )


def test_m3_a_second_different_po_number_goes_to_review(ctx: pipeline.RunContext) -> None:
    email = G02_EMAIL.replace(
        "Mit freundlichen", "Betrifft auch Bestellung 4500000005\nMit freundlichen"
    )
    route, reasons = route_and_reasons(_run(ctx, email))
    assert route is Route.BUYER_REVIEW and "two different PO numbers" in reasons[0]


def test_m3_a_po_number_in_quoted_history_is_ignored() -> None:
    email = "From: a@b.c\nTo: purchasing@buyer.example\nSubject: AB\n\n> Bestellung 4500000005 (old)\nBestellung 4500000042 bestaetigt\n"
    found = RuleExtractor().extract(RawDocument(doc_id="t", email_text=email, attachment_text=""))[
        0
    ]
    assert found.po_number.value == "4500000042" and found.notes == []


def test_m3_unverified_po_number_goes_to_review(ctx: pipeline.RunContext) -> None:
    class Invented:
        name = "invented"

        def extract(self, doc: RawDocument) -> list[ConfirmationExtract]:
            found = RuleExtractor().extract(doc)[0]
            fake = ExtractedField(
                value="4500000042", evidence=Evidence(quote="order number 4500000042")
            )
            return [found.model_copy(update={"po_number": fake})]

    route, reasons = route_and_reasons(_run(ctx, G02_EMAIL, extractor=Invented()))
    assert route is Route.BUYER_REVIEW and "PO number" in reasons[0]


class NamedSupplier:
    name = "named"

    def __init__(self, supplier: str) -> None:
        self.supplier = supplier

    def extract(self, doc: RawDocument) -> list[ConfirmationExtract]:
        found = RuleExtractor().extract(doc)[0]
        field = ExtractedField(value=self.supplier, evidence=Evidence(quote=self.supplier))
        return [found.model_copy(update={"supplier_name": field})]


def test_m3_supplier_of_another_master_record_goes_to_review(ctx: pipeline.RunContext) -> None:
    names = {s.supplier_id: s.name for s in ctx.master.suppliers}
    other = next(n for i, n in names.items() if i != PO_42.supplier_id)  # type: ignore[union-attr]
    route, reasons = route_and_reasons(_run(ctx, G02_EMAIL, extractor=NamedSupplier(other)))
    assert route is Route.BUYER_REVIEW and other in reasons[0]


@pytest.mark.parametrize("name", ["Totally Unknown Trading Ltd", ""])
def test_m3_an_unknown_supplier_name_is_no_evidence(ctx: pipeline.RunContext, name: str) -> None:
    assert (
        route_and_reasons(_run(ctx, G02_EMAIL, extractor=NamedSupplier(name)))[0]
        is Route.AUTO_ACCEPT
    )


# ---- L4, L6 ------------------------------------------------------------------------------
def test_l4_review_mode_alone_gives_a_reason() -> None:
    d = decide(line(), profile=None)
    assert d.route is Route.BUYER_REVIEW
    assert d.reasons == ["Supplier is still in review mode for match"]


def test_l6_a_po_line_nobody_confirmed_has_confidence_zero() -> None:
    base = DecideContext(cfg=DECIDE_CFG, confidence=1.0, profile=None, po_date=PO.po_date)
    unmatched = SimpleNamespace(confirmation_index=None, po_line_no=1, method="none", score=0.0)
    d = pipeline._decide_one(unmatched, [], {}, PO, base)  # type: ignore[arg-type]
    assert d.exceptions == [ExceptionType.UNMATCHED_LINE] and d.confidence == 0.0


# ---- M6: only eval code reads truth ------------------------------------------------------
def test_m6_export_lives_in_eval_and_nothing_else_outside_reads_truth() -> None:
    src = BASE / "src" / "poagent"
    assert (src / "eval" / "export.py").is_file()
    outside = [p for p in src.rglob("*.py") if "eval" not in p.parts and "synth" not in p.parts]
    assert [p.name for p in outside if "load_truth" in p.read_text()] == []


# ---- L9: the spend ledger and Retry-After -------------------------------------------------------
def test_l9_concurrent_spend_is_not_lost(tmp_path: Path) -> None:
    client = make(_cfg(tmp_path), FakeOpenAI())
    threads = [
        threading.Thread(target=lambda: [client._add_spend(0.001) for _ in range(20)])
        for _ in range(8)
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert client.spent_usd() == pytest.approx(0.16)
    assert [p.name for p in client._ledger.parent.iterdir()] == ["spend_usd.txt"]


@pytest.mark.parametrize("content", ["not a number", "", "-3", "nan", "inf"])
def test_l9_a_corrupt_ledger_stops_the_run_cleanly(tmp_path: Path, content: str) -> None:
    client = make(_cfg(tmp_path), FakeOpenAI(_reply("x")))
    client._ledger.parent.mkdir(parents=True)
    client._ledger.write_text(content)
    with pytest.raises(BudgetExceededError, match="corrupt"):
        client.complete("m", "s", "u")


@pytest.mark.parametrize(
    ("header", "wait"), [("-5", 0.0), ("nan", 10.0), ("1e9", 60.0), ("0", 0.0)]
)
def test_l9_retry_after_is_clamped(tmp_path: Path, header: str, wait: float) -> None:
    sleeps: list[float] = []
    assert (
        make(_cfg(tmp_path), FakeOpenAI(_limit(header), _reply("ok")), sleeps)
        .complete("m", "s", "u")
        .text
        == "ok"
    )
    assert sleeps == [wait]


# ---- CLI --------------------------------------------------------------------------------------
runner = CliRunner()


def test_cli_run_case_on_a_missing_folder_or_without_email_is_a_plain_error(tmp_path: Path) -> None:
    for folder in (tmp_path / "nope", tmp_path):
        result = runner.invoke(cli.app, ["run-case", str(folder)])
        assert (
            result.exit_code == 2
            and "Traceback" not in result.output
            and not isinstance(result.exception, FileNotFoundError)
        )


def test_cli_a_refused_repeat_test_run_prints_the_guard_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from poagent.eval.run import GuardRefusedError

    def refuse(*_: Any) -> None:
        raise GuardRefusedError("the test split was already used")

    monkeypatch.setattr("poagent.eval.commands.cmd_eval", refuse)
    result = runner.invoke(cli.app, ["eval", "--split", "test"])
    assert result.exit_code == 2 and "already used" in result.output
    assert not isinstance(result.exception, GuardRefusedError)


def test_l6_the_stress_test_decides_an_unconfirmed_po_line_like_the_pipeline() -> None:
    from poagent.eval.stress import FULL, VARIANTS, _decide_match
    from poagent.models import LineMatch

    base = DecideContext(cfg=DECIDE_CFG, confidence=1.0, profile=None, po_date=PO.po_date)
    unmatched = LineMatch(confirmation_index=None, po_line_no=1, method="none", score=0.0)
    d = _decide_match(
        unmatched, SimpleNamespace(normalised=[]), PO, None, VARIANTS[FULL], base, None
    )  # type: ignore[arg-type]
    assert d.confidence == 0.0

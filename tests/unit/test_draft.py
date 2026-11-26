"""draft.py: supplier email for ASK_SUPPLIER lines; code checks every fact."""
# ruff: noqa: E501

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from poagent.config import load_config
from poagent.draft import _checks, _issues, draft_email
from poagent.llm import BudgetExceededError, LLMReply, MissingReplyError
from poagent.models import (
    DocumentDecision,
    ExceptionType,
    LineDecision,
    POLine,
    PurchaseOrder,
    Route,
    Supplier,
)

CFG = load_config(Path(__file__).parents[2] / "config.yaml")
PO = PurchaseOrder(
    po_number="4500000013",
    supplier_id="S06",
    po_date=date(2027, 3, 1),
    lines=[
        POLine(line_no=n, material_id="M001", description="Blech", quantity=Decimal("3600"), unit="KG",
               unit_price=Decimal("1.2544"), currency="EUR", requested_date=date(2027, 5, 4), criticality="A")
        for n in (1, 2, 3)
    ],
)  # fmt: skip
DE = Supplier(
    supplier_id="S06",
    name="Donauwerk",
    country="AT",
    currency="EUR",
    language="de",
    email="orders@donauwerk-handels.example",
    sender_domains=["donauwerk-handels.example"],
)
EN = DE.model_copy(update={"language": "en"})


def line(no: int, route: Route, *reasons: str) -> LineDecision:
    return LineDecision(po_line_no=no, exceptions=[ExceptionType.MISSING_INFO], route=route, confidence=0.9,
                        reasons=list(reasons), diffs={}, record_confirmed=False, date_status="none", alert=None)  # fmt: skip


def decision(*lines: LineDecision) -> DocumentDecision:
    return DocumentDecision(doc_id="d", po_number="4500000013", line_decisions=list(lines),
                            route=Route.ASK_SUPPLIER, confidence=0.9, supplier_email_draft=None)  # fmt: skip


ASK = decision(
    line(1, Route.ASK_SUPPLIER, "Delivery date missing"),
    line(2, Route.ASK_SUPPLIER, "unit_price has two different values in the document"),
)


class FakeModel:
    def __init__(self, *texts: str | Exception) -> None:
        self.texts = list(texts)
        self.users: list[str] = []

    def complete(
        self,
        model: str,
        system: str,
        user: str,
        *,
        json_schema: dict[str, Any] | None = None,
        images: Sequence[bytes] = (),
    ) -> LLMReply:
        self.users.append(user)
        item = self.texts.pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMReply(text=item, cost_usd=0.0, ms=0.0, cached=False)


def test_issues_come_from_ask_lines_only() -> None:
    mixed = decision(line(1, Route.BUYER_REVIEW, "Delivery date missing"), *ASK.line_decisions)
    assert [(i.line_no, i.kind, i.field) for i in _issues(mixed, PO)] == [
        (1, "missing", "delivery_date"),
        (2, "two_values", "unit_price"),
    ]


@pytest.mark.parametrize(("supplier", "words", "ours"), [
    (DE, ["Sehr geehrte", "Position 1", "Liefertermin", "Bestellung 4500000013"], "2027-05-04"),
    (EN, ["Dear Sir or Madam", "Item 2", "unit price", "order 4500000013"], "1.2544 EUR"),
])  # fmt: skip
def test_template_is_in_the_suppliers_language_and_passes_every_check(
    supplier: Supplier, words: list[str], ours: str
) -> None:
    text, checks = draft_email(ASK, PO, supplier, None, CFG)
    assert all(w in text for w in words) and ours in text
    assert checks == {
        "po_number_present": True,
        "numbers_in_issue_list": True,
        "language_matches": True,
        "every_issue_asked": True,
    }


def test_no_question_no_email() -> None:
    assert draft_email(
        decision(line(1, Route.BUYER_REVIEW, "Delivery date missing")), PO, DE, None, CFG
    ) == ("", {})


GOOD = "Betreff: Bestellung 4500000013\n\nSehr geehrte Damen und Herren,\n\nbitte bestätigen Sie für Position 1 den Liefertermin (bestellt: 2027-05-04) und den Preis für Position 2 (1.2544 EUR). Vielen Dank und freundliche Grüße"


def test_a_model_draft_that_passes_is_used() -> None:
    model = FakeModel(GOOD)
    text, checks = draft_email(ASK, PO, DE, model, CFG)
    assert text == GOOD and all(checks.values()) and len(model.users) == 1
    assert '"language": "de"' in model.users[0] and '"kind": "missing"' in model.users[0]


def test_failed_draft_is_regenerated_once_with_the_failed_checks() -> None:
    model = FakeModel(
        "Betreff: Bestellung 4500000013 Sehr geehrte, bitte Position 1 und 99 Stück", GOOD
    )
    text, _ = draft_email(ASK, PO, DE, model, CFG)
    assert text == GOOD and "numbers_in_issue_list" in model.users[1]


def test_two_failed_drafts_fall_back_to_the_template() -> None:
    wrong_language = (
        "Subject: Order 4500000013. Dear Sir, please confirm line 1 and line 2 of the order."
    )
    model = FakeModel(wrong_language, wrong_language)
    text, checks = draft_email(ASK, PO, DE, model, CFG)
    assert text.startswith("Betreff:") and all(checks.values())


@pytest.mark.parametrize("failure", [MissingReplyError("not recorded")])
def test_a_model_error_falls_back_to_the_template(failure: Exception) -> None:
    text, checks = draft_email(ASK, PO, DE, FakeModel(failure), CFG)
    assert text.startswith("Betreff:") and all(checks.values())


def test_budget_exhaustion_is_not_swallowed() -> None:
    with pytest.raises(BudgetExceededError):
        draft_email(ASK, PO, DE, FakeModel(BudgetExceededError("cap")), CFG)


@pytest.mark.parametrize(
    ("text", "failing"),
    [
        (
            "Bestellung 4500000013: bitte Position 1 bestätigen, Menge 3600 KG, sehr geehrte Damen",
            [],
        ),
        ("Bitte Position 1 Menge bestätigen, sehr geehrte Damen und Herren", ["po_number_present"]),
        (
            "Bestellung 4500000013 Position 1: Menge 4601 Stück, bitte, sehr geehrte Damen",
            ["numbers_in_issue_list"],
        ),
        (
            "Order 4500000013: please confirm line 1 Menge, dear Sir, your order",
            ["language_matches"],
        ),
        (
            "Bestellung 4500000013: bitte den Liefertermin für Position 1, sehr geehrte Damen",
            ["every_issue_asked"],
        ),
    ],
)
def test_each_code_check_fails_on_its_own(text: str, failing: list[str]) -> None:
    issues = _issues(decision(line(1, Route.ASK_SUPPLIER, "Quantity missing")), PO)
    checks = _checks(text, PO, issues, "de")
    assert [name for name, ok in checks.items() if not ok] == failing


CONTRADICTION_ON_3 = decision(
    line(1, Route.ASK_SUPPLIER, "Delivery date missing"),
    line(3, Route.ASK_SUPPLIER, "quantity 3600 in earlier confirmation upload-3f2a9c, 3500 now"),
)


def test_a_draft_that_asks_about_the_wrong_field_is_replaced_by_one_naming_every_issue() -> None:
    wrong = (
        "Subject: Order 4500000013\n\nHello,\n\nplease send the delivery date for line 1.\n\nThanks"
    )
    model = FakeModel(wrong, wrong)
    text, checks = draft_email(CONTRADICTION_ON_3, PO, EN, model, CFG)
    rows = text.splitlines()
    assert "- Item 1 (Blech): The delivery date is missing (our order: 2027-05-04)." in text
    assert any(
        r.startswith("- Item 3 (Blech): The quantity differs") and "before 3600, now 3500" in r
        for r in rows
    )
    assert all(checks.values()) and "every_issue_asked" in model.users[1]
    assert "upload-3f2a9c" not in model.users[0] + text

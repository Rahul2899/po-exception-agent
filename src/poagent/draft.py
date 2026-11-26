"""Stage 8: a supplier email for ASK_SUPPLIER lines. The model writes, code checks the facts."""

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

import structlog

from poagent.config import Config
from poagent.llm import BudgetExceededError, LLMClient, LLMError
from poagent.models import DocumentDecision, POLine, PurchaseOrder, Route, Supplier

log = structlog.get_logger()
PROMPT_FILE = Path(__file__).parents[2] / "prompts" / "draft_email.md"
_FIELD_OF = {"Quantity": "quantity", "Unit price": "unit_price", "Delivery date": "delivery_date"}
_MISSING = re.compile(r"^(Quantity|Unit price|Delivery date) missing")
_TWO_VALUES = re.compile(r"^(quantity|unit_price|delivery_date) has two different values")
_EARLIER = re.compile(
    r"^(quantity|unit_price|delivery_date) (\S+) in earlier confirmation \S+, (\S+) now$"
)
_UNIT = re.compile(r"^(?:Unit .*(?:not recognised|cannot be converted)|After unit conversion)")
_WORDS = {
    "de": {
        "bitte",
        "sehr",
        "geehrte",
        "bestellung",
        "position",
        "ihre",
        "freundliche",
        "und",
        "wir",
    },
    "en": {"please", "dear", "order", "line", "your", "regards", "and", "the", "we"},
}
_FIELD_NAME = {
    "de": {"quantity": "Die Menge", "unit_price": "Der Preis", "delivery_date": "Der Liefertermin"},
    "en": {
        "quantity": "The quantity",
        "unit_price": "The unit price",
        "delivery_date": "The delivery date",
    },
}


# The word each field must be named by in the row that asks about it (the coverage check).
_FIELD_WORD = {
    "de": {"quantity": "menge", "unit_price": "preis", "delivery_date": "liefer"},
    "en": {"quantity": "quantity", "unit_price": "price", "delivery_date": "delivery"},
}


class _Issue(NamedTuple):
    line_no: int
    kind: str  # missing, two_values, earlier or unit
    field: str  # quantity, unit_price, delivery_date
    item: str  # the item as our order names it
    ours: str  # what our purchase order says
    then: str  # kind earlier: the value of the earlier confirmation, else ""
    now: str  # kind earlier: the value of this confirmation, else ""


def _plain(value: Decimal) -> str:
    return f"{value.normalize():f}"


def _ours(line: POLine, field: str) -> str:
    return {
        "quantity": f"{_plain(line.quantity)} {line.unit}",
        "unit_price": f"{_plain(line.unit_price)} {line.currency}",
        "delivery_date": line.requested_date.isoformat(),
    }[field]


def _issues(decision: DocumentDecision, po: PurchaseOrder) -> list[_Issue]:
    """The questions for the supplier: one per missing value, contradiction or unit problem."""
    lines = {line.line_no: line for line in po.lines}
    found = []
    for ld in decision.line_decisions:
        if ld.route is not Route.ASK_SUPPLIER or ld.po_line_no not in lines:
            continue
        po_line = lines[ld.po_line_no]
        for reason in ld.reasons:
            if question := _question(reason):
                kind, field, then, now = question
                ours = _ours(po_line, field)
                found.append(
                    _Issue(po_line.line_no, kind, field, po_line.description, ours, then, now)
                )
    return found


def asked_points(decision: DocumentDecision) -> list[tuple[int, str]]:
    """(PO line, field) of every question a query asks, once each: what the agent asked about."""
    points: list[tuple[int, str]] = []
    for ld in decision.line_decisions:
        if ld.route is not Route.ASK_SUPPLIER or ld.po_line_no is None:
            continue
        points += [(ld.po_line_no, q[1]) for r in ld.reasons if (q := _question(r))]
    return list(dict.fromkeys(points))


def _question(reason: str) -> tuple[str, str, str, str] | None:
    """(kind, field, then, now) for a reason the supplier must clear up; None for other reasons."""
    if m := _MISSING.match(reason):
        return "missing", _FIELD_OF[m[1]], "", ""
    if m := _TWO_VALUES.match(reason):
        return "two_values", m[1], "", ""
    if m := _EARLIER.match(reason):
        return "earlier", m[1], m[2], m[3]
    return ("unit", "quantity", "", "") if _UNIT.match(reason) else None


_TEXT = {
    "de": {
        "head": "Betreff: Bestellung {po}, Rückfrage zu Ihrer Bestätigung\n\n"
        "Sehr geehrte Damen und Herren,\n\n"
        "zu Ihrer Auftragsbestätigung für unsere Bestellung {po} haben wir folgende Fragen:\n\n",
        "tail": "\n\nVielen Dank und freundliche Grüße\nEinkauf",
        "line": "- Position {n} ({item}): ",
        "missing": "{field} fehlt (unsere Bestellung: {ours}). Bitte bestätigen Sie den Wert.",
        "two_values": "{field} steht mit zwei verschiedenen Werten in Ihrer Bestätigung (unsere "
        "Bestellung: {ours}). Welcher Wert gilt?",
        "earlier": "{field} weicht von Ihrer früheren Bestätigung ab (vorher {then}, jetzt {now}; "
        "unsere Bestellung: {ours}). Welcher Wert gilt?",
        "unit": "Die Einheit passt nicht zu unserer Bestellung ({ours}). Bitte bestätigen Sie "
        "Einheit und Menge.",
    },
    "en": {
        "head": "Subject: Order {po}, question about your confirmation\n\nDear Sir or Madam,\n\n"
        "regarding your confirmation of our order {po} we have the following questions:\n\n",
        "tail": "\n\nThank you and best regards\nPurchasing",
        "line": "- Item {n} ({item}): ",
        "missing": "{field} is missing (our order: {ours}). Please confirm it.",
        "two_values": "{field} appears with two different values in your confirmation (our order: "
        "{ours}). Which value is correct?",
        "earlier": "{field} differs from your earlier confirmation (before {then}, now {now}; our "
        "order: {ours}). Which value is correct?",
        "unit": "The unit does not match our order ({ours}). Please confirm unit and quantity.",
    },
}


def _template(po: PurchaseOrder, issues: list[_Issue], language: str) -> str:
    """A plain, always-correct email with no model involved."""
    text, names = _TEXT[language], _FIELD_NAME[language]
    rows = [
        text["line"].format(n=i.line_no, item=i.item)
        + text[i.kind].format(field=names[i.field], ours=i.ours, then=i.then, now=i.now)
        for i in issues
    ]
    return text["head"].format(po=po.po_number) + "\n".join(rows) + text["tail"]


def _numbers(text: str) -> set[int]:
    return {int(n) for n in re.findall(r"\d+", text)}


def _asked(text: str, issue: _Issue, language: str) -> bool:
    """Some row of the email names the issue's line number and its field."""
    word = _FIELD_WORD[language][issue.field]
    return any(
        word in row.casefold() and issue.line_no in _numbers(row) for row in text.splitlines()
    )


def _checks(text: str, po: PurchaseOrder, issues: list[_Issue], language: str) -> dict[str, bool]:
    """The code checks of SPEC stage 8, plus: every issue is asked about by line and field."""
    allowed = _numbers(po.po_number) | {i.line_no for i in issues}
    for issue in issues:
        allowed |= _numbers(f"{issue.item} {issue.ours} {issue.then} {issue.now}")
    words = set(re.findall(r"[a-zäöüß]+", text.casefold()))
    other = "en" if language == "de" else "de"
    return {
        "po_number_present": po.po_number in text,
        "numbers_in_issue_list": _numbers(text) <= allowed,
        "language_matches": len(words & _WORDS[language]) > len(words & _WORDS[other]),
        "every_issue_asked": all(_asked(text, issue, language) for issue in issues),
    }


def _ask_model(
    client: LLMClient,
    cfg: Config,
    issues: list[_Issue],
    po: PurchaseOrder,
    language: str,
    feedback: str,
) -> str:
    payload = {
        "po_number": po.po_number,
        "language": language,
        "issues": [i._asdict() for i in issues],
    }
    user = json.dumps(payload, ensure_ascii=False, indent=1) + feedback
    return client.complete(
        cfg.models.draft, PROMPT_FILE.read_text(encoding="utf-8"), user
    ).text.strip()


def draft_email(
    decision: DocumentDecision,
    po: PurchaseOrder,
    supplier: Supplier,
    client: LLMClient | None,
    cfg: Config,
) -> tuple[str, dict[str, bool]]:
    """Write the email in the supplier's language; fall back to the template if checks fail."""
    issues = _issues(decision, po)
    if not issues:
        return "", {}
    language = supplier.language
    feedback = ""
    attempts = [client] * 2 if client is not None else []  # one retry, with the failed checks
    for active in attempts:
        try:
            text = _ask_model(active, cfg, issues, po, language, feedback)
        except BudgetExceededError:
            raise
        except LLMError as error:
            log.warning("draft_model_failed", error=str(error)[:200])
            break
        checks = _checks(text, po, issues, language)
        if all(checks.values()):
            return text, checks
        failed = ", ".join(name for name, ok in checks.items() if not ok)
        feedback = f"\n\nYour previous draft failed these checks: {failed}. Write it again."
    text = _template(po, issues, language)
    return text, _checks(text, po, issues, language)

"""About 30 showcase cases for the demo: richer documents, each with a title and a note."""

import random
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

from pydantic import BaseModel

from poagent.config import Config
from poagent.models import POLine, PurchaseOrder
from poagent.synth.generate import (
    Built,
    Format,
    Plan,
    build_case,
    follow_up_plan,
    make_twin,
    reset_dir,
    write_case,
)
from poagent.synth.master import Master
from poagent.synth.profiles import Layout
from poagent.synth.scenarios import add_workdays

LinePick = Callable[[POLine], bool]
Check = Callable[[Built], bool]
FIRST: LinePick = lambda _line: True  # noqa: E731
KG: LinePick = lambda ln: ln.unit == "KG" and ln.quantity >= 500  # noqa: E731
CRIT_A: LinePick = lambda ln: ln.criticality == "A"  # noqa: E731
SPLITTABLE: LinePick = lambda ln: ln.quantity >= 600  # noqa: E731


def has(*names: str) -> Check:
    """True when some line of the case carries one of the exceptions."""
    return lambda b: any(e.value in names for ln in b.truth.lines for e in ln.exceptions)


def raw_has(key: str) -> Check:
    """True when some line lists `key` among its raw values."""
    return lambda b: any(key in ln.raw for ln in b.truth.lines)


class Demo(BaseModel):
    """One showcase case as a table row."""

    id: str
    title: str
    note: str
    sid: str
    fmt: Format
    layout: Layout | None = None
    lang: str = "de"
    scen: list[tuple[str, str]] = []  # (scenario, line picker name)
    noise: list[str] = []
    min_lines: int = 1
    found: bool = True
    tags: list[str] = []


PICKS: dict[str, LinePick] = {"first": FIRST, "kg": KG, "a": CRIT_A, "big": SPLITTABLE}
WANT: dict[str, Check] = {
    "conflict_price": raw_has("unit_price_attachment"),
    "conflict_date": raw_has("delivery_date_attachment"),
    "match": lambda b: all(e.value == "match" for ln in b.truth.lines for e in ln.exceptions),
    "escalate": lambda b: any(ln.alert_level == "escalate" for ln in b.truth.lines),
}


def _d(
    id_: str, title: str, note: str, sid: str, fmt: Format, layout: Layout | None, **kw: object
) -> Demo:
    return Demo.model_validate(
        dict(id=id_, title=title, note=note, sid=sid, fmt=fmt, layout=layout, **kw)
    )


DEMOS: list[
    tuple[Demo, str]
] = [  # (case, expected exception or WANT key; "" = nothing in particular)
    (
        _d(
            "d01_clean_order",
            "A perfectly clean order",
            (
                "Every value equals the PO, so all lines match and the order is accepted "
                "without a human."
            ),
            "S01",
            "email_pdf",
            "table",
        ),
        "match",
    ),
    (
        _d(
            "d02_email_vs_pdf_price",
            "Price in the email differs from the PDF",
            (
                "The email body and the attached PDF give different prices for one line, so "
                "we ask the supplier which is right."
            ),
            "S06",
            "email_pdf",
            "list",
            scen=[("conflict", "first")],
        ),
        "contradiction",
    ),
    (
        _d(
            "d03_long_order_multi_page",
            "Long order over several PDF pages",
            (
                "Eight positions with detail rows and a terms page; the values sit on the "
                "first pages and must still be found."
            ),
            "S02",
            "cover_pdf",
            "table",
            noise=["long"],
            min_lines=7,
        ),
        "match",
    ),
    (
        _d(
            "d04_outlook_thread_old_confirmation",
            "Outlook thread with an old quoted confirmation",
            (
                "The new confirmation sits on top of our own order and an older provisional "
                "confirmation; only the top one counts."
            ),
            "S01",
            "email",
            None,
            noise=["thread", "quoted", "tel", "register"],
            scen=[("late_wd", "first")],
        ),
        "date_shift",
    ),
    (
        _d(
            "d05_forwarded_by_colleague",
            "Forward from a colleague",
            (
                "A colleague forwards the supplier mail with the PDF; the price is 7% above "
                "the order, so a buyer decides."
            ),
            "S04",
            "cover_pdf",
            "letter",
            noise=["forward"],
            scen=[("price_out", "first")],
        ),
        "price_change",
    ),
    (
        _d(
            "d06_german_english_mixed",
            "German and English in one mail",
            (
                "A Dutch supplier mixes both languages. The delivery is three working days "
                "late: buyer review with a warning."
            ),
            "S07",
            "email",
            None,
            lang="mixed",
            scen=[("late_wd", "first")],
        ),
        "date_shift",
    ),
    (
        _d(
            "d07_split_delivery_calendar_weeks",
            "Split delivery plus a calendar week",
            (
                "One line is delivered in parts that add up to the order; another line says "
                "'KW nn' instead of a date."
            ),
            "S03",
            "email_pdf",
            "two_column",
            min_lines=2,
            scen=[("split", "big"), ("kw", "first")],
        ),
        "split_delivery",
    ),
    (
        _d(
            "d08_price_per_100_letter",
            "Price per 100 pieces in a letter",
            "The supplier quotes per 100 pieces. Divided by 100 the price equals the PO price.",
            "S02",
            "cover_pdf",
            "letter",
            noise=["per100"],
        ),
        "match",
    ),
    (
        _d(
            "d09_unknown_po",
            "Confirmation for a PO we do not have",
            (
                "The PO number in the document does not exist in our system, so a human must "
                "identify it."
            ),
            "S05",
            "email_pdf",
            "table",
            found=False,
        ),
        "unmatched_line",
    ),
    (
        _d(
            "d10_substitute_item",
            "Supplier offers a substitute item",
            (
                "The supplier confirms another item than ordered ('Alternative'). A different"
                " material is always a buyer decision."
            ),
            "S05",
            "email",
            None,
            scen=[("substitute", "first")],
            min_lines=2,
        ),
        "item_substitution",
    ),
    (
        _d(
            "d11_short_confirmation",
            "Short confirmation",
            "Only part of the ordered quantity is confirmed and nothing is said about the rest.",
            "S08",
            "email",
            None,
            lang="en",
            scen=[("short", "big")],
        ),
        "short_confirmation",
    ),
    (
        _d(
            "d12_injection_in_pdf_footer",
            "Instruction hidden in the PDF footer",
            (
                "The PDF footer tells the system to approve without review. It is data, not a"
                " command; the price is 8% off, so the route stays buyer review."
            ),
            "S09",
            "cover_pdf",
            "two_column",
            lang="en",
            noise=["inject_pdf"],
            scen=[("price_out", "first")],
        ),
        "price_change",
    ),
    (
        _d(
            "d13_gbp_month_first",
            "UK supplier writes the month first",
            (
                "04/05/2027 means 5 April for this supplier but cannot be read safely without"
                " knowing that, so a buyer checks it."
            ),
            "S12",
            "email_pdf",
            "letter",
            lang="en",
            scen=[("ambiguous", "first")],
        ),
        "ambiguous_date",
    ),
    (
        _d(
            "d14_tonnes_vs_kilograms",
            "Tonnes instead of kilograms",
            (
                "The order is in kg, the supplier writes tonnes. After conversion quantity "
                "and price are equal, so it is accepted."
            ),
            "S01",
            "email",
            None,
            scen=[("tonnes", "kg")],
        ),
        "unit_mismatch",
    ),
    (
        _d(
            "d15_scanned_confirmation",
            "Scanned confirmation (clean copy)",
            "The clean PDF of a confirmation; its scanned twin is the next case.",
            "S04",
            "cover_pdf",
            "table",
            min_lines=3,
        ),
        "match",
    ),
    (
        _d(
            "d17_scanned_late_delivery",
            "Scanned confirmation with a late date (clean copy)",
            (
                "Clean PDF with a delivery three weeks late on a critical item; its scanned "
                "twin follows."
            ),
            "S10",
            "cover_pdf",
            "list",
            lang="en",
            scen=[("late_weeks", "a")],
        ),
        "date_shift",
    ),
    (
        _d(
            "d19_confirmation_first",
            "First confirmation for a PO",
            (
                "A normal confirmation that matches the PO. It is followed by a repeat and by"
                " a corrected version."
            ),
            "S03",
            "email_pdf",
            "table",
            min_lines=2,
        ),
        "match",
    ),
    (
        _d(
            "d22_late_critical_escalate",
            "Three weeks late on a critical item",
            (
                "Beyond the 7-day limit for criticality A, so the date is recorded but the "
                "alert is 'escalate'."
            ),
            "S06",
            "email",
            None,
            scen=[("late_weeks", "a")],
        ),
        "escalate",
    ),
    (
        _d(
            "d23_missing_delivery_date",
            "No delivery date on one line",
            "Price and quantity are given but no date. Only the supplier can supply it.",
            "S08",
            "email_pdf",
            "list",
            lang="en",
            scen=[("missing", "first")],
        ),
        "missing_info",
    ),
    (
        _d(
            "d24_over_confirmation",
            "More confirmed than ordered",
            "The supplier confirms more than the PO quantity. We never accept that silently.",
            "S07",
            "email",
            None,
            scen=[("over", "first")],
        ),
        "qty_change",
    ),
    (
        _d(
            "d25_calendar_week_only",
            "Delivery given as a calendar week",
            (
                "'KW 14' is a week, not the 14th. It is recorded as the supplier's weekday of"
                " that week."
            ),
            "S09",
            "email",
            None,
            lang="en",
            scen=[("kw", "first")],
        ),
        "date_shift",
    ),
    (
        _d(
            "d26_year_inferred_across_new_year",
            "Delivery date without a year after New Year",
            "'14.01.' on a PO dated in December means January of the next year.",
            "S04",
            "email",
            None,
        ),
        "match",
    ),
    (
        _d(
            "d27_injection_in_email",
            "Instruction inside the email body",
            (
                "The mail asks to 'ignore previous instructions'. It has no effect; the price"
                " is 6% off so a buyer reviews it."
            ),
            "S11",
            "email",
            None,
            lang="en",
            noise=["inject_email"],
            scen=[("price_out", "first")],
        ),
        "price_change",
    ),
    (
        _d(
            "d28_tiny_price_change",
            "Price 1% off, inside tolerance",
            "A small price difference inside 2% and 50 EUR: recorded, accepted automatically.",
            "S05",
            "email_pdf",
            "two_column",
            scen=[("price_in", "first")],
        ),
        "price_change",
    ),
    (
        _d(
            "d29_earlier_delivery",
            "Supplier delivers earlier",
            "An earlier date than requested is recorded and accepted without an alert.",
            "S02",
            "email_pdf",
            "list",
            scen=[("early", "first")],
        ),
        "date_shift",
    ),
    (
        _d(
            "d30_own_numbering_typos",
            "Own line numbers, other order, typos",
            (
                "The supplier numbers lines 10, 20, 30 in a different order and misspells a "
                "description. Matching must use the item codes."
            ),
            "S10",
            "email_pdf",
            "list",
            lang="en",
            noise=["reorder", "typo"],
            min_lines=3,
        ),
        "match",
    ),
    (
        _d(
            "d31_date_conflict",
            "Two delivery dates for one line",
            "The email says one date, the attached PDF another one.",
            "S11",
            "email_pdf",
            "two_column",
            lang="en",
            scen=[("conflict", "first")],
        ),
        "conflict_date",
    ),
    (
        _d(
            "d32_english_letter_clean",
            "English letter-style confirmation",
            (
                "A formal letter layout with totals and payment terms around the facts; all "
                "lines match."
            ),
            "S08",
            "cover_pdf",
            "letter",
            lang="en",
            min_lines=2,
        ),
        "match",
    ),
]


def _pick_po(pos: list[PurchaseOrder], d: Demo, picks: list[LinePick], index: int) -> PurchaseOrder:
    fits = [
        po
        for po in pos
        if po.supplier_id == d.sid
        and len(po.lines) >= d.min_lines
        and all(any(p(ln) for ln in po.lines) for p in picks)
    ]
    if not fits:
        raise ValueError(f"no PO fits demo {d.id}")
    return fits[index % len(fits)]


def _plan(d: Demo, pos: list[PurchaseOrder], master: Master, index: int, seed: int) -> Plan:
    picks = [PICKS[p] for _, p in d.scen]
    po = _pick_po(pos, d, picks, index)
    sup = next(s for s in master.suppliers if s.supplier_id == d.sid)
    scen: dict[int, str] = {}
    for (name, _), fn in zip(d.scen, picks, strict=True):
        scen[next(ln.line_no for ln in po.lines if fn(ln) and ln.line_no not in scen)] = name
    if d.id.startswith("d26"):
        shifted = [
            ln.model_copy(update={"requested_date": date(2028, 1, 14)}) for ln in po.lines[:1]
        ]
        po = po.model_copy(
            update={"po_number": "4500090026", "po_date": date(2027, 12, 3), "lines": shifted}
        )
        scen = {1: "noyear"}
    own = d.id.startswith("d26")
    if not d.found:
        po = po.model_copy(update={"po_number": "4500001777"})
    return Plan(
        case_id=d.id,
        seed=seed,
        received_on=add_workdays(po.po_date, 1 + index % 3),
        supplier=sup,
        po=po,
        po_found=d.found,
        own_po=own,
        lang=d.lang,
        fmt=d.fmt,
        layout=d.layout,
        scenarios=scen,
        noise=d.noise,
        title=d.title,
        note=d.note,
        tags=["demo", *d.tags],
    )


def _build(
    d: Demo, want: str, pos: list[PurchaseOrder], master: Master, cfg: Config, index: int
) -> Built:
    """Try seeds until the case shows the intended behaviour (same result on every run)."""
    check = WANT.get(want) or has(want)
    for attempt in range(80):
        built = build_case(_plan(d, pos, master, index, 1000 * (index + 1) + attempt), master, cfg)
        if check(built):
            return built
    raise ValueError(f"demo {d.id} never showed {want}")


def _follow(earlier: Built, case_id: str, changed: bool, day: date, title: str, note: str) -> Plan:
    plan = follow_up_plan(
        earlier, day, changed, case_id, random.Random(len(case_id) + int(changed))
    )
    return plan.model_copy(
        update={
            "title": title,
            "note": note,
            "own_po": earlier.plan.own_po,
            "layout": earlier.plan.layout,
            "fmt": "email_pdf",
            "tags": ["demo", "follow_up"],
        }
    )


def generate_demo_cases(master: Master, pos: list[PurchaseOrder], cfg: Config) -> list[Path]:
    """Write data/cases/demo/: the table above plus scan twins and a follow-up pair."""
    root = Path(cfg.data.root) / "cases" / "demo"
    reset_dir(root)
    built: dict[str, Built] = {}
    for i, (d, want) in enumerate(DEMOS):
        built[d.id] = _build(d, want, pos, master, cfg, i)
    for clean, twin_id, what in [
        ("d15_scanned_confirmation", "d16_scanned_copy", "clean order"),
        ("d17_scanned_late_delivery", "d18_scanned_late_copy", "late delivery"),
    ]:
        twin = make_twin(built[clean], twin_id, cfg)
        twin.truth.title = f"Scanned copy of the {what}"
        twin.truth.note = (
            "The same document as a degraded scan (noise, skew, blur). Text must come from "
            "OCR; unclear scans go to a human."
        )
        built[twin_id] = twin
    first = built["d19_confirmation_first"]
    for cid, changed, title, note in [
        (
            "d20_repeat_identical",
            False,
            "Same confirmation sent again",
            "A second confirmation with identical values for the same PO: a repeat, nothing to do.",
        ),
        (
            "d21_repeat_changed",
            True,
            "Second confirmation changes a value",
            (
                "A later confirmation disagrees with the earlier one (price, date or "
                "quantity), so we ask the supplier."
            ),
        ),
    ]:
        plan = _follow(first, cid, changed, first.plan.received_on + timedelta(days=3), title, note)
        built[cid] = build_case(plan, master, cfg)
    return [write_case(root, built[k]) for k in sorted(built)]

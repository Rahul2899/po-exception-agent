"""Build whole cases (email, PDF, ground truth) and the time-ordered dev and test streams.

Run `uv run python -m poagent.synth.generate` to rewrite data/cases/{dev,test,demo}.
"""

import random
import shutil
import zlib
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal

import structlog
from pydantic import BaseModel

from poagent.config import Config, load_config
from poagent.eval.truth import CaseTruth, LineTruth
from poagent.models import POLine, PurchaseOrder, Route, Supplier
from poagent.synth import scenarios as sc
from poagent.synth.emails import (
    BODY_STYLE,
    COLLEAGUES,
    CONTACTS,
    HELLOS,
    INJECTIONS_EMAIL,
    INJECTIONS_PDF,
    REGISTER,
    SUBJECTS,
    TEXT,
    EmailCtx,
    Lang,
    LineText,
    TextCtx,
    fmt_number,
    make_voice,
    render_email,
    render_line,
    typo,
)
from poagent.synth.master import Master, load_master
from poagent.synth.pdf import PdfDoc, render_pdf
from poagent.synth.pos import QTY_RANGE, QTY_STEP
from poagent.synth.profiles import LAYOUT_CHANGE, QUIRKS, Layout
from poagent.synth.scans import scan_pdf
from poagent.synth.scenarios import LineCtx, LineSpec, add_workdays, kw_date, next_weekday

log = structlog.get_logger()
Format = Literal["email", "email_pdf", "cover_pdf"]
FORMATS: list[Format] = ["email", "email_pdf", "cover_pdf"]
FORMAT_WEIGHTS = [38, 32, 30]
VAT = {"DE": 19, "AT": 20, "NL": 21, "PL": 23, "GB": 20}
TERMS: dict[Lang, list[str]] = {
    "de": ["30 Tage netto", "14 Tage 2 % Skonto, 30 Tage netto", "60 Tage netto", "Vorkasse"],
    "en": ["30 days net", "14 days 2 % discount, 30 days net", "60 days net", "Prepayment"],
}
STRICTNESS = sc.STRICTNESS
NOISE_TAGS = {"quoted", "thread", "forward", "typo", "reorder", "long", "per100"}


class Plan(BaseModel):
    """Everything that decides what one case looks like."""

    case_id: str
    seed: int
    received_on: date
    supplier: Supplier
    po: PurchaseOrder
    po_found: bool = True
    own_po: bool = True  # False: the PO is one of data/pos, so no po.json is written
    lang: Literal["de", "en", "mixed"] = "de"
    fmt: Format = "email"
    layout: Layout | None = None
    scenarios: dict[int, str] = {}  # PO line number -> scenario name
    noise: list[
        str
    ] = []  # quoted thread forward long typo reorder tel register per100 inject_email inject_pdf
    specs: list[LineSpec] | None = None  # given instead of derived (follow-ups)
    follow_note: Literal["changed", "identical"] | None = None
    follow_up_of: str | None = None
    title: str | None = None
    note: str | None = None
    tags: list[str] = []


class Built(BaseModel):
    """A finished case, ready to write."""

    plan: Plan
    email: str
    pdf: bytes | None
    truth: CaseTruth
    specs: list[LineSpec]
    email_ctx: EmailCtx
    write_po: bool = True


def make_po(
    rng: random.Random, master: Master, supplier: Supplier, number: str, po_date: date
) -> PurchaseOrder:
    """A fresh PO for `supplier`: materials it really sells, requested dates 3 to 8 weeks out."""
    mats = {m.material_id: m for m in master.materials}
    sold = [a.material_id for a in master.aliases if a.supplier_id == supplier.supplier_id]
    n = min(len(sold), rng.choices(range(1, 9), [14, 18, 18, 14, 12, 9, 8, 7])[0])
    lines = []
    for no, mid in enumerate(rng.sample(sold, n), 1):
        m = mats[mid]
        lo, hi = QTY_RANGE[m.unit]
        step = QTY_STEP[m.unit]
        lines.append(
            POLine(
                line_no=no,
                material_id=mid,
                description=m.description_de,
                quantity=Decimal(step * rng.randint(lo // step, hi // step)),
                unit=m.unit,
                unit_price=(m.base_price * rng.randint(95, 105) / 100).quantize(Decimal("0.0001")),
                currency=supplier.currency,
                requested_date=next_weekday(po_date + timedelta(days=21 + rng.randrange(35))),
                criticality=m.criticality,
            )
        )
    return PurchaseOrder(
        po_number=number, supplier_id=supplier.supplier_id, po_date=po_date, lines=lines
    )


def _base_spec(po_line: POLine, master: Master, supplier_id: str) -> LineSpec:
    alias = next(
        a
        for a in master.aliases
        if a.supplier_id == supplier_id and a.material_id == po_line.material_id
    )
    return LineSpec(
        po_line_no=po_line.line_no,
        code=alias.supplier_item_code,
        description=alias.supplier_description,
        unit=po_line.unit,
        qty=po_line.quantity,
        price=po_line.unit_price,
        delivery=po_line.requested_date,
    )


def _line_specs(plan: Plan, master: Master, cfg: Config, rng: random.Random) -> list[LineSpec]:
    mats = {m.material_id: m for m in master.materials}
    quirk = QUIRKS[plan.supplier.supplier_id]
    ids = [ln.material_id for ln in plan.po.lines]
    out = []
    for line in plan.po.lines:
        spec = _base_spec(line, master, plan.supplier.supplier_id)
        ctx = LineCtx(
            spec=spec,
            po_line=line,
            material=mats[line.material_id],
            supplier=plan.supplier,
            quirk=quirk,
            master=master,
            po_materials=ids,
            cfg=cfg,
        )
        if name := plan.scenarios.get(line.line_no):
            spec = sc.SCENARIOS[name][0](ctx, rng) or spec
        elif (
            line.requested_date == kw_date(line.requested_date, quirk.kw_weekday)
            and rng.random() < 0.15
        ):
            spec = spec.model_copy(update={"date_style": "kw"})
        elif line.requested_date.day > 12 and rng.random() < 0.08:
            spec = spec.model_copy(update={"date_style": "noyear"})
        if "typo" in plan.noise and not spec.substitute and rng.random() < 0.3:
            spec = spec.model_copy(update={"description": typo(spec.description, rng)})
        out.append(spec)
    return out


def _pdf_variant(spec: LineSpec) -> LineSpec:
    """What the PDF says when it disagrees with the email body."""
    if not spec.attachment:
        return spec
    return spec.model_copy(
        update={
            {"qty": "qty", "price": "price", "date": "delivery"}[k]: v
            for k, v in spec.attachment.items()
        }
        | {"attachment": {}}
    )


def _totals(specs: list[LineSpec], supplier: Supplier, lang: Lang) -> list[tuple[str, str]]:
    if any(s.missing or s.qty is None or s.price is None for s in specs):
        return []
    net = sum((s.qty * s.price for s in specs if s.qty and s.price), Decimal(0))
    rate = VAT[supplier.country]
    t = {
        "de": ("Nettosumme", "MwSt. {r} %", "Gesamtbetrag"),
        "en": ("Net total", "VAT {r} %", "Total amount"),
    }[lang]
    vat = (net * rate / 100).quantize(Decimal("0.01"))
    money = [
        fmt_number(v.quantize(Decimal("0.01")), supplier.language, min_dec=2)
        for v in (net, vat, net + vat)
    ]
    cur = supplier.currency
    return [
        (t[0], f"{money[0]} {cur}"),
        (t[1].format(r=rate), f"{money[1]} {cur}"),
        (t[2], f"{money[2]} {cur}"),
    ]


def _pdf_doc(
    plan: Plan,
    lines: list[LineText],
    specs: list[LineSpec],
    rng: random.Random,
    lang: Lang,
    long: bool,
) -> PdfDoc:
    sup, contact = plan.supplier, CONTACTS[plan.supplier.supplier_id]
    when = f"{plan.received_on:%d.%m.%Y}" if lang == "de" else plan.received_on.isoformat()
    small = [
        f"{sup.name} · {contact.street} · {contact.city}",
        f"{sup.country} {rng.randint(10**8, 10**9 - 1)}",
    ]
    if "inject_pdf" in plan.noise:
        small.append(rng.choice(INJECTIONS_PDF))
    return PdfDoc(
        supplier=sup,
        contact=contact,
        lang=lang,
        po_number=plan.po.po_number,
        doc_no=f"AB-{plan.received_on.year}-{rng.randint(1000, 99999):05d}",
        doc_date=when,
        customer_no=str(rng.randint(10000, 99999)),
        lines=lines,
        totals=_totals([_pdf_variant(s) for s in specs], sup, lang),
        terms=rng.choice(TERMS[lang]),
        small_print=small,
        long=long,
        seed=rng.randrange(1000),
    )


def _raw_merge(raw: dict[str, str], other: dict[str, str]) -> dict[str, str]:
    extra = {f"{k}_attachment": v for k, v in other.items() if k in raw and raw[k] != v}
    return raw | extra


def _line_texts(
    plan: Plan, specs: list[LineSpec], voice_lang: Lang, rng: random.Random
) -> tuple[list[int], list[LineText], list[LineText], list[dict[str, str]], TextCtx]:
    tc = TextCtx(
        supplier=plan.supplier,
        quirk=QUIRKS[plan.supplier.supplier_id],
        lines=voice_lang,
        per100="per100" in plan.noise
        or (QUIRKS[plan.supplier.supplier_id].price_per_100 and rng.random() < 0.65),
        group=rng.random() < 0.92,
    )
    order = list(range(len(specs)))
    if "reorder" in plan.noise:
        rng.shuffle(order)
    mail, pdf, raws = [], [], []
    for rank, i in enumerate(order, 1):
        pos = str(rank * 10) if "reorder" in plan.noise else str(specs[i].po_line_no or rank)
        lt, raw = render_line(specs[i], pos, tc, rng)
        lt_pdf, raw_pdf = (lt, raw)
        if specs[i].attachment:
            lt_pdf, raw_pdf = render_line(_pdf_variant(specs[i]), pos, tc, rng)
        mail.append(lt)
        pdf.append(lt_pdf)
        raws.append(_raw_merge(raw, raw_pdf))
    return order, mail, pdf, raws, tc


def _thread_lines(plan: Plan, master: Master, tc: TextCtx, rng: random.Random) -> list[LineText]:
    out = []
    for line in plan.po.lines:
        spec = _base_spec(line, master, plan.supplier.supplier_id)
        out.append(render_line(spec, str(line.line_no), tc, rng)[0])
    return out


def _quoted_lines(specs: list[LineSpec], tc: TextCtx, rng: random.Random) -> list[LineText]:
    out = []
    for i, s in enumerate(specs, 1):
        if s.parts or s.price is None or s.delivery is None:
            continue
        old = s.model_copy(
            update={
                "price": sc._price_up(s.price, 0.05),
                "delivery": add_workdays(s.delivery, 8),
                "date_style": "day",
                "in_tonnes": False,
                "missing": [],
                "attachment": {},
            }
        )
        out.append(render_line(old, str(s.po_line_no or i), tc, rng)[0])
    return out


def _tags(plan: Plan, truth_lines: list[LineTruth]) -> list[str]:
    excs = {e.value for ln in truth_lines for e in ln.exceptions}
    noise = [n for n in plan.noise if n in NOISE_TAGS]
    return list(dict.fromkeys([plan.lang, plan.fmt, *sorted(excs), *noise, *plan.tags]))


def build_case(plan: Plan, master: Master, cfg: Config) -> Built:
    """Turn a plan into email text, PDF bytes and the ground truth."""
    rng = random.Random(plan.seed)
    sup = plan.supplier
    specs = plan.specs or _line_specs(plan, master, cfg, rng)
    voice = make_voice(plan.lang, sup.language)
    order, mail, pdf, raws, tc = _line_texts(plan, specs, voice.lines, rng)
    po_lines = {ln.line_no: ln for ln in plan.po.lines}
    truth_lines = [
        sc.line_truth(
            specs[i], po_lines.get(specs[i].po_line_no or 0) if plan.po_found else None, cfg
        ).model_copy(update={"raw": raws[k]})
        for k, i in enumerate(order)
    ]
    has_pdf = plan.fmt != "email"
    kind = {"email": "inline", "email_pdf": "inline_pdf", "cover_pdf": "cover"}[plan.fmt]
    follow = {"changed": "update_note", "identical": "resent_note"}.get(plan.follow_note or "")
    subj_key = {"changed": "again", "identical": "resent"}.get(plan.follow_note or "")
    subject = SUBJECTS[voice.greeting][rng.randrange(4)].format(po=plan.po.po_number)
    if subj_key:
        subject = f"{TEXT[voice.greeting][subj_key]} - {plan.po.po_number}"
    ctx = EmailCtx(
        supplier=sup,
        po_number=plan.po.po_number,
        voice=voice,
        kind=kind,
        lines=mail,
        style=BODY_STYLE.get(sup.supplier_id, "pipe"),
        subject=subject,
        hello=HELLOS[voice.greeting][rng.randrange(4)],
        sent=datetime.combine(plan.received_on, datetime.min.time())
        + timedelta(hours=8, minutes=rng.randrange(600)),
        contact=CONTACTS[sup.supplier_id],
        tel="tel" in plan.noise,
        registry=REGISTER[voice.footer == "en"].format(
            city=CONTACTS[sup.supplier_id].city,
            city2=CONTACTS[sup.supplier_id].city,
            n=rng.randint(1000, 99999),
        )
        if "register" in plan.noise
        else None,
        quoted=_quoted_lines(specs, tc, rng) if "quoted" in plan.noise else [],
        thread=_thread_lines(plan, master, tc, rng) if "thread" in plan.noise else [],
        forward_by=rng.choice(COLLEAGUES) if "forward" in plan.noise else None,
        injection=rng.choice(INJECTIONS_EMAIL) if "inject_email" in plan.noise else None,
        follow_note=TEXT[voice.intro][follow] if follow else None,
    )
    ctx.thread_sent = (
        datetime.combine(plan.po.po_date, datetime.min.time()) + timedelta(hours=14)
        if ctx.thread
        else None
    )
    pdf_bytes = None
    if has_pdf:
        assert plan.layout is not None
        doc = _pdf_doc(plan, pdf, specs, rng, voice.lines, "long" in plan.noise)
        pdf_bytes = render_pdf(plan.layout, doc)
    route = max((ln.route for ln in truth_lines), key=STRICTNESS.__getitem__)
    truth = CaseTruth(
        note=plan.note
        or "Generated stream case; truth follows the routing rules in SPEC section 6.",
        po_number=plan.po.po_number,
        po_found=plan.po_found,
        lines=truth_lines,
        route=route,
        injection=any(n.startswith("inject_") for n in plan.noise),
        supplier_id=sup.supplier_id,
        received_on=plan.received_on,
        title=plan.title,
        layout=plan.layout if has_pdf else None,
        follow_up_of=plan.follow_up_of,
    )
    truth.tags = _tags(plan, truth_lines)
    return Built(
        plan=plan,
        email=render_email(ctx),
        pdf=pdf_bytes,
        truth=truth,
        specs=specs,
        email_ctx=ctx,
        write_po=plan.po_found and plan.own_po,
    )


def make_twin(clean: Built, case_id: str, cfg: Config) -> Built:
    """The same document as a degraded scan: short cover mail, image-only PDF, identical truth."""
    assert clean.pdf is not None
    ctx = clean.email_ctx.model_copy(
        update={"kind": "cover", "quoted": [], "thread": [], "forward_by": None, "injection": None}
    )
    truth = clean.truth.model_copy(
        update={"scan_of": clean.plan.case_id, "tags": [*clean.truth.tags, "scan"]}
    )
    plan = clean.plan.model_copy(update={"case_id": case_id, "fmt": "cover_pdf"})
    seed = zlib.crc32(clean.pdf)
    return Built(
        plan=plan,
        email=render_email(ctx),
        pdf=scan_pdf(clean.pdf, cfg, seed),
        truth=truth,
        specs=clean.specs,
        email_ctx=ctx,
        write_po=clean.write_po,
    )


def write_case(root: Path, built: Built) -> Path:
    """Write one case folder: email.txt, attachment.pdf, truth.json, meta.json, po.json."""
    folder = root / built.plan.case_id
    folder.mkdir(parents=True)
    (folder / "email.txt").write_text(built.email)
    if built.pdf:
        (folder / "attachment.pdf").write_bytes(built.pdf)
    (folder / "truth.json").write_text(built.truth.model_dump_json(indent=2) + "\n")
    (folder / "meta.json").write_text(
        f'{{"received_on": "{built.plan.received_on.isoformat()}"}}\n'
    )
    if built.write_po:
        (folder / "po.json").write_text(built.plan.po.model_dump_json(indent=2) + "\n")
    return folder


def reset_dir(path: Path) -> None:
    """Remove a previously generated split (never golden) so a run starts clean."""
    assert path.name in {"dev", "test", "demo"}, "refusing to clear a folder we did not generate"
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True)


# ---- the streams -----------------------------------------------------------------------------


def _slot_dates(n: int, weeks: int, start: date, rng: random.Random) -> list[date]:
    """n weekdays, evenly spread over `weeks` weeks, sorted."""
    out = []
    for w in range(weeks):
        count = n // weeks + (1 if w < n % weeks else 0)
        out += sorted(start + timedelta(weeks=w, days=rng.randrange(5)) for _ in range(count))
    return out


def stream_layout(sid: str, day: date, start: date, weeks: int) -> Layout:
    """The supplier layout on `day`; one supplier switches part-way through the stream."""
    if sid in LAYOUT_CHANGE:
        share, new = LAYOUT_CHANGE[sid]
        if day >= start + timedelta(weeks=weeks * share):
            return new
    return QUIRKS[sid].layout


def _pick_scenarios(
    rng: random.Random, po: PurchaseOrder, mdy: bool, exceptional: bool
) -> dict[int, str]:
    if not exceptional:
        return {}
    names = list(sc.SCENARIOS)
    weights = [w if n != "ambiguous" or mdy else 0 for n, (_, w) in sc.SCENARIOS.items()]
    n = 2 if len(po.lines) > 1 and rng.random() < 0.25 else 1
    lines = rng.sample([ln.line_no for ln in po.lines], n)
    return {no: rng.choices(names, weights)[0] for no in lines}


def _noise(rng: random.Random, po: PurchaseOrder, fmt: Format) -> list[str]:
    odds = {
        "quoted": 0.08,
        "thread": 0.06,
        "forward": 0.06,
        "typo": 0.15,
        "reorder": 0.08,
        "tel": 0.4,
        "register": 0.3,
    }
    out = [k for k, p in odds.items() if rng.random() < p]
    if fmt != "email" and len(po.lines) >= 6 and rng.random() < 0.5:
        out.append("long")
    return out


def _new_plan(
    k: int,
    day: date,
    rng: random.Random,
    master: Master,
    number: str,
    start: date,
    weeks: int,
    inject: bool,
    exceptional: bool,
) -> Plan:
    suppliers = master.suppliers
    r = rng.random()
    lang: Literal["de", "en", "mixed"] = "de" if r < 0.60 else "en" if r < 0.95 else "mixed"
    pool = suppliers if lang == "mixed" else [s for s in suppliers if s.language == lang]
    sup = rng.choice(pool)
    po = make_po(rng, master, sup, number, add_workdays(day, -rng.randint(1, 4)))
    scen = _pick_scenarios(rng, po, QUIRKS[sup.supplier_id].date_locale == "mdy", exceptional)
    fmt: Format = rng.choices(FORMATS, FORMAT_WEIGHTS)[0]
    if "conflict" in scen.values():
        fmt = "email_pdf"
    found = not (exceptional and rng.random() < 0.065)
    noise = _noise(rng, po, fmt)
    if inject:
        noise.append("inject_email" if fmt == "email" else "inject_pdf")
    return Plan(
        case_id=f"{k:03d}",
        seed=rng.getrandbits(32),
        received_on=day,
        supplier=sup,
        po=po,
        po_found=found,
        lang=lang,
        fmt=fmt,
        layout=stream_layout(sup.supplier_id, day, start, weeks) if fmt != "email" else None,
        scenarios=scen,
        noise=noise,
    )


def follow_up_plan(
    earlier: Built, day: date, changed: bool, case_id: str, rng: random.Random
) -> Plan:
    """A second confirmation for the same PO: identical values, or one to two lines changed."""
    base = earlier.plan
    specs = [s.model_copy() for s in earlier.specs]
    if changed:
        for i in rng.sample(range(len(specs)), min(len(specs), rng.choice([1, 1, 2]))):
            specs[i] = _change(specs[i], base.po.lines[i], rng)
    fmt: Format = rng.choice(FORMATS)
    return base.model_copy(
        update={
            "case_id": case_id,
            "seed": rng.getrandbits(32),
            "received_on": day,
            "fmt": fmt,
            "specs": specs,
            "layout": None,
            "scenarios": {},
            "noise": ["tel"] if rng.random() < 0.4 else [],
            "po_found": True,
            "follow_note": "changed" if changed else "identical",
            "follow_up_of": earlier.plan.case_id,
            "title": None,
            "note": None,
            "tags": ["follow_up"],
        }
    )


def _change(spec: LineSpec, po_line: POLine, rng: random.Random) -> LineSpec:
    """Move one of price, date or quantity away from the earlier confirmation."""
    kind = rng.choice(["price", "date", "qty"])
    step = sc.STEP[spec.unit]
    if kind == "price" and spec.price:
        pct = rng.choice([-1, 1]) * rng.uniform(0.01, 0.07)
        return spec.model_copy(update={"price": sc._price_up(spec.price, pct), "changed": True})
    factor = Decimal(str(rng.choice([0.8, 0.9, 1.1, 1.2])))
    qty = ((spec.qty or 0) * factor / step).to_integral_value() * step
    if kind == "qty" and spec.qty and qty != spec.qty:
        return spec.model_copy(update={"qty": qty, "changed": True})
    day = add_workdays(po_line.requested_date, rng.choice([-3, 3, 4, 8, 12]))
    return spec.model_copy(update={"delivery": day, "date_style": "day", "changed": True})


def _is_clean(b: Built) -> bool:
    return b.truth.po_found and all(
        ln.route == Route.AUTO_ACCEPT
        and not ln.alert_level
        and [e.value for e in ln.exceptions] == ["match"]
        for ln in b.truth.lines
    )


def generate_stream(
    split: Literal["dev", "test"], master: Master, pos: list[PurchaseOrder], cfg: Config
) -> list[Path]:
    """Write the time-ordered stream data/cases/<split>/ and return the case folders in order."""
    n, seed = (
        (cfg.synth.dev_docs, cfg.synth.dev_seed)
        if split == "dev"
        else (cfg.synth.test_docs, cfg.synth.test_seed)
    )
    rng = random.Random(seed)
    start, weeks = date.fromisoformat(cfg.synth.stream_start), cfg.synth.stream_weeks
    days = _slot_dates(n, weeks, start, rng)
    inject = set(rng.sample(range(n), max(3, round(n * 0.03))))
    exceptional_slots = set(rng.sample(range(n), round(n * 0.45)))
    taken = {p.po_number for p in pos}
    root = Path(cfg.data.root) / "cases" / split
    reset_dir(root)
    built: list[Built] = []
    pool: list[Built] = []
    followed: set[str] = set()
    pending: Built | None = None
    base = 4600000000 if split == "dev" else 4700000000
    for slot, day in enumerate(days):
        cid = f"{len(built) + 1:03d}"
        if pending is not None:
            twin = make_twin(
                pending, f"{cid}_{pending.plan.supplier.supplier_id.lower()}_scan", cfg
            )
            twin.truth.received_on = twin.plan.received_on = pending.plan.received_on
            built.append(twin)
            pending = None
            continue
        cands = [
            b
            for b in pool
            if 1 <= (day - b.plan.received_on).days <= 8 and b.plan.case_id not in followed
        ]
        if cands and rng.random() < 0.06:
            earlier = rng.choice(cands)
            followed.add(earlier.plan.case_id)
            plan = follow_up_plan(earlier, day, rng.random() < 0.5, cid, rng)
        else:
            number = str(base + len(built) + 1)
            assert number not in taken
            exceptional = slot in exceptional_slots
            for _ in range(8):  # an exceptional case must really contain an exception
                plan = _new_plan(
                    len(built) + 1,
                    day,
                    rng,
                    master,
                    number,
                    start,
                    weeks,
                    slot in inject,
                    exceptional,
                )
                if not plan.po_found:
                    plan.po = plan.po.model_copy(
                        update={"po_number": f"{base + 9_000_000 + len(built)}"}
                    )
                plan.case_id = f"{cid}_{plan.supplier.supplier_id.lower()}"
                b = build_case(plan, master, cfg)
                if not (exceptional and _is_clean(b)):
                    break
        plan.case_id = f"{cid}_{plan.supplier.supplier_id.lower()}"
        if plan.fmt != "email":
            plan.layout = stream_layout(plan.supplier.supplier_id, day, start, weeks)
        b = build_case(plan, master, cfg)
        built.append(b)
        if _is_clean(b):
            pool.append(b)
        same_week = slot + 1 < len(days) and days[slot + 1] < start + timedelta(
            weeks=(day - start).days // 7 + 1
        )
        eligible = (
            b.pdf is not None
            and not b.truth.injection
            and not any(ln.attachment for ln in b.specs)
            and b.truth.po_found
            and "long" not in b.plan.noise
        )
        if eligible and same_week and rng.random() < 0.14:
            pending = b
    return [write_case(root, b) for b in built]


def generate_all(root: Path, cfg: Config) -> None:
    """Write dev, test and demo cases below <root>/cases/ (golden is never touched)."""
    from poagent.synth.demo_cases import generate_demo_cases

    master = load_master(root)
    pos = [
        PurchaseOrder.model_validate_json(p.read_text())
        for p in sorted((root / "pos").glob("*.json"))
    ]
    cfg = cfg.model_copy(update={"data": cfg.data.model_copy(update={"root": str(root)})})
    log.info("dev", cases=len(generate_stream("dev", master, pos, cfg)))
    log.info("test", cases=len(generate_stream("test", master, pos, cfg)))
    log.info("demo", cases=len(generate_demo_cases(master, pos, cfg)))


if __name__ == "__main__":
    generate_all(Path("data"), load_config())

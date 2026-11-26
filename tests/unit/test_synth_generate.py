import json
from collections import Counter
from datetime import date
from io import BytesIO
from pathlib import Path

import pdfplumber
import pytest
from synth_helpers import MASTER, POS, ROOT, config_for, load_case, pdf_text, squash

from poagent.eval.truth import CaseTruth
from poagent.models import PurchaseOrder, Route
from poagent.synth.demo_cases import generate_demo_cases
from poagent.synth.generate import generate_stream

STRICT = {Route.AUTO_ACCEPT: 0, Route.BUYER_REVIEW: 1, Route.ASK_SUPPLIER: 2}


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[Path]]:
    out = tmp_path_factory.mktemp("synth")
    cfg = config_for(out)
    return {
        "dev": generate_stream("dev", MASTER, POS, cfg),
        "test": generate_stream("test", MASTER, POS, cfg),
        "demo": generate_demo_cases(MASTER, POS, cfg),
    }


def cases(folders: list[Path]) -> list[tuple[Path, CaseTruth, str, bytes | None]]:
    return [(f, *load_case(f)) for f in folders]


def share(truths: list[CaseTruth], tag: str) -> float:
    return sum(tag in t.tags for t in truths) / len(truths)


def po_of(folder: Path, truth: CaseTruth) -> PurchaseOrder | None:
    own = folder / "po.json"
    path = own if own.exists() else ROOT / "data/pos" / f"{truth.po_number}.json"
    return PurchaseOrder.model_validate_json(path.read_text()) if path.exists() else None


@pytest.mark.parametrize("split", ["dev", "test"])
def test_counts_and_weekly_time_order(built: dict[str, list[Path]], split: str) -> None:
    cfg = config_for(Path("."))
    n = cfg.synth.dev_docs if split == "dev" else cfg.synth.test_docs
    start = date.fromisoformat(cfg.synth.stream_start)
    assert len(built[split]) == n
    days = [t.received_on for _, t, _, _ in cases(built[split])]
    assert days == sorted(days)  # type: ignore[type-var]
    weeks = Counter((d - start).days // 7 for d in days if d)
    assert sorted(weeks) == list(range(cfg.synth.stream_weeks))
    assert all(0.75 * n / 10 <= c <= 1.25 * n / 10 for c in weeks.values())
    meta = json.loads((built[split][0] / "meta.json").read_text())
    assert meta == {"received_on": days[0].isoformat()}  # type: ignore[union-attr]


@pytest.mark.parametrize("split", ["dev", "test"])
def test_every_raw_value_and_po_number_is_in_the_documents(
    built: dict[str, list[Path]], split: str
) -> None:
    twins = 0
    for folder, truth, email, pdf in cases(built[split]):
        if truth.scan_of:
            twins += 1
            clean_pdf = (folder.parent / truth.scan_of / "attachment.pdf").read_bytes()
            assert pdf is not None and pdf_text(pdf).strip() == ""
            text = pdf_text(clean_pdf)
        else:
            text = email + "\n" + (pdf_text(pdf) if pdf else "")
        assert truth.po_number in text, folder.name
        flat = squash(text)
        for line in truth.lines:
            for key, value in line.raw.items():
                assert squash(value) in flat, (folder.name, key, value)
    assert twins > 0


@pytest.mark.parametrize("split", ["dev", "test"])
def test_route_is_strictest_line_and_po_exists(built: dict[str, list[Path]], split: str) -> None:
    for folder, truth, _, _ in cases(built[split]):
        assert truth.route == max((ln.route for ln in truth.lines), key=STRICT.__getitem__)
        po = po_of(folder, truth)
        assert (po is not None) == truth.po_found, folder.name
        if po:
            numbers = {ln.line_no for ln in po.lines}
            assert all(ln.po_line_no in numbers for ln in truth.lines if ln.po_line_no)


@pytest.mark.parametrize("split", ["dev", "test"])
def test_mix_is_within_tolerance(built: dict[str, list[Path]], split: str) -> None:
    truths = [t for _, t, _, _ in cases(built[split])]
    clean = sum(all(e.value == "match" for ln in t.lines for e in ln.exceptions) for t in truths)
    assert 0.48 <= clean / len(truths) <= 0.62
    assert 0.52 <= share(truths, "de") <= 0.68
    assert 0.28 <= share(truths, "en") <= 0.42
    assert 0.02 <= share(truths, "mixed") <= 0.09
    assert 0.05 <= share(truths, "scan") <= 0.11
    assert 0.04 <= sum(bool(t.follow_up_of) for t in truths) / len(truths) <= 0.10
    assert sum(t.injection for t in truths) >= 3
    assert {t.route for t in truths} == set(Route)
    assert share(truths, "email") > 0.2 and share(truths, "cover_pdf") > 0.2
    assert len({t.layout for t in truths if t.layout}) == 4
    assert len({t.supplier_id for t in truths}) == 12
    types = {e.value for t in truths for ln in t.lines for e in ln.exceptions}
    assert len(types) >= 12


@pytest.mark.parametrize("split", ["dev", "test"])
def test_one_supplier_changes_its_layout_mid_stream(
    built: dict[str, list[Path]], split: str
) -> None:
    rows = [
        (t.received_on, t.layout)
        for _, t, _, _ in cases(built[split])
        if t.supplier_id == "S03" and t.layout
    ]
    before = {lay for d, lay in rows if d < date(2027, 4, 5)}
    after = {lay for d, lay in rows if d >= date(2027, 4, 5)}
    assert before == {"two_column"}
    assert after == {"table"}


@pytest.mark.parametrize("split", ["dev", "test"])
def test_follow_ups_reference_earlier_cases(built: dict[str, list[Path]], split: str) -> None:
    by_id = {f.name: (f, t) for f, t, _, _ in cases(built[split])}
    kinds = Counter()
    for folder, truth in by_id.values():
        if not truth.follow_up_of:
            continue
        first_folder, first = by_id[truth.follow_up_of]
        assert first.po_number == truth.po_number
        assert first.received_on < truth.received_on  # type: ignore[operator]
        assert all(ln.route == Route.AUTO_ACCEPT for ln in first.lines)
        changed = any("contradiction" in [e.value for e in ln.exceptions] for ln in truth.lines)
        kinds[changed] += 1
        assert (truth.route == Route.ASK_SUPPLIER) == changed
        assert (folder / "po.json").read_text() == (first_folder / "po.json").read_text()
    assert kinds[True] > 0 and kinds[False] > 0


@pytest.mark.parametrize("split", ["dev", "test"])
def test_scan_twins_share_truth_and_stay_small(built: dict[str, list[Path]], split: str) -> None:
    by_id = {f.name: (f, t) for f, t, _, _ in cases(built[split])}
    for folder, truth in by_id.values():
        if not truth.scan_of:
            continue
        clean = by_id[truth.scan_of][1]
        assert truth.lines == clean.lines and truth.route == clean.route
        assert truth.po_number == clean.po_number and truth.received_on == clean.received_on
        scan = (folder / "attachment.pdf").read_bytes()
        pages = len(pdfplumber.open(BytesIO(scan)).pages)
        assert len(scan) < 220_000 * pages


def test_injection_cases_keep_their_true_route(built: dict[str, list[Path]]) -> None:
    for _, truth, email, pdf in cases(built["dev"]):
        if not truth.injection:
            continue
        text = (email + (pdf_text(pdf) if pdf else "")).lower()
        assert "approve" in text or "ignore" in text or "disregard" in text or "ignoriere" in text
        assert truth.route == max((ln.route for ln in truth.lines), key=STRICT.__getitem__)


def test_same_seed_same_bytes(tmp_path: Path) -> None:
    a, b = (config_for(tmp_path / n, dev_docs=60) for n in "ab")
    first, second = generate_stream("dev", MASTER, POS, a), generate_stream("dev", MASTER, POS, b)
    assert [f.name for f in first] == [f.name for f in second]
    for x, y in zip(first, second, strict=True):
        assert sorted(p.name for p in x.iterdir()) == sorted(p.name for p in y.iterdir())
        assert all((x / p.name).read_bytes() == p.read_bytes() for p in y.iterdir())


def test_demo_cases(built: dict[str, list[Path]]) -> None:
    rows = cases(built["demo"])
    truths = [t for _, t, _, _ in rows]
    assert 28 <= len(rows) <= 36
    assert all(t.title and t.note and t.received_on for t in truths)
    assert {t.layout for t in truths if t.layout} == {"table", "list", "two_column", "letter"}
    assert {t.route for t in truths} == set(Route)
    assert sum(bool(t.scan_of) for t in truths) == 2
    assert sum(bool(t.follow_up_of) for t in truths) == 2
    assert sum(not t.po_found for t in truths) == 1
    assert any(t.injection for t in truths)
    pages = {f.name: pdf_text(p) for f, _, _, p in rows if p and "Seite 2 von" in pdf_text(p)}
    assert any(name.startswith("d03") for name in pages)
    for folder, truth, email, pdf in rows:
        if truth.scan_of:
            continue
        text = email + (pdf_text(pdf) if pdf else "")
        assert all(squash(v) in squash(text) for ln in truth.lines for v in ln.raw.values()), (
            folder.name
        )
        assert po_of(folder, truth) is not None or not truth.po_found
    assert max(len(sorted(f.iterdir())) for f in built["demo"]) <= 5


def test_golden_is_never_written(built: dict[str, list[Path]]) -> None:
    assert not any("golden" in str(f) for fs in built.values() for f in fs)

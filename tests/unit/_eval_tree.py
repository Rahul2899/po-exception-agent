"""A tiny data tree (master, golden, dev) in a temp folder, with a fake pipeline over it."""

import shutil
from datetime import date, timedelta
from pathlib import Path

from _eval_fixtures import AUTO, BASE, REVIEW, Row, X, make_run, make_truth

from poagent.models import CaseRun

START = date(2027, 3, 1)
CLEAN = Row(raw=("10", "1,00", "01.04.2027"))
WRONG = Row(  # truth: review; the system auto-accepts
    raw=("10", "1,00", "01.04.2027"),
    true_route=REVIEW,
    true_exc=[X.QTY_CHANGE],
    route=AUTO,
    exc=[X.MATCH],
)
ROWS: dict[str, Row] = {}


def make_tree(base: Path) -> Path:
    """data/master (copied), empty golden and dev; returns the data root."""
    root = base / "data"
    shutil.copytree(BASE / "data" / "master", root / "master")
    (root / "cases" / "golden").mkdir(parents=True)
    (root / "cases" / "dev").mkdir(parents=True)
    ROWS.clear()
    return root


def add_case(
    root: Path, split: str, name: str, row: Row, supplier: str, day: int | None = None
) -> None:
    folder = root / "cases" / split / name
    folder.mkdir(parents=True)
    when = START + timedelta(days=day) if day is not None else None
    truth = make_truth([row], supplier_id=supplier, received_on=when)
    (folder / "truth.json").write_text(truth.model_dump_json())
    ROWS[name] = row


def fake_run(case: Path, *, ms: float = 10.0, cost: float = 0.0) -> CaseRun:
    """The row as the system saw it: its own route and exceptions."""
    return make_run(case.name, [ROWS[case.name]], ms=ms, cost=cost)

"""Generate synthetic purchase orders from the master data. Same seed, same POs."""

import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from poagent.models import Material, POLine, PurchaseOrder
from poagent.synth.master import Master

START = date(2027, 3, 1)  # a Monday; requested dates fall on weekdays in the next WEEKS weeks
WEEKS = 12
QTY_RANGE = {"PCE": (50, 5000), "KG": (100, 5000), "TNE": (2, 40)}
QTY_STEP = {"PCE": 50, "KG": 50, "TNE": 1}


def _line(no: int, m: Material, currency: str, rng: random.Random) -> POLine:
    lo, hi = QTY_RANGE[m.unit]
    step = QTY_STEP[m.unit]
    return POLine(
        line_no=no,
        material_id=m.material_id,
        description=m.description_de,
        quantity=Decimal(step * rng.randint(lo // step, hi // step)),
        unit=m.unit,
        unit_price=(m.base_price * rng.randint(95, 105) / 100).quantize(Decimal("0.0001")),
        currency=currency,
        requested_date=START + timedelta(weeks=rng.randrange(WEEKS), days=rng.randrange(5)),
        criticality=m.criticality,
    )


def generate_pos(master: Master, seed: int, n: int = 150) -> list[PurchaseOrder]:
    """Make `n` POs; each line is a material its supplier really sells (has an alias for)."""
    rng = random.Random(seed)
    materials = {m.material_id: m for m in master.materials}
    suppliers = {s.supplier_id: s for s in master.suppliers}
    sold: dict[str, list[str]] = {}
    for a in master.aliases:
        sold.setdefault(a.supplier_id, []).append(a.material_id)
    pos = []
    for i in range(n):
        sid = rng.choice(list(suppliers))
        ids = rng.sample(sold[sid], rng.randint(1, min(8, len(sold[sid]))))
        lines = [
            _line(no, materials[m], suppliers[sid].currency, rng) for no, m in enumerate(ids, 1)
        ]
        pos.append(
            PurchaseOrder(
                po_number=str(4500000001 + i),
                supplier_id=sid,
                po_date=min(line.requested_date for line in lines) - timedelta(days=21),
                lines=lines,
            )
        )
    return pos


def write_pos(pos: list[PurchaseOrder], root: Path | str = "data") -> None:
    """Write one JSON file per PO to <root>/pos/."""
    out = Path(root) / "pos"
    out.mkdir(parents=True, exist_ok=True)
    for po in pos:
        (out / f"{po.po_number}.json").write_text(po.model_dump_json(indent=2) + "\n")

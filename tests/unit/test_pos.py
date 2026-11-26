from pathlib import Path

from poagent.models import PurchaseOrder
from poagent.synth.master import load_master
from poagent.synth.pos import generate_pos, write_pos

master = load_master()
pos = generate_pos(master, seed=42)
materials = {m.material_id: m for m in master.materials}
suppliers = {s.supplier_id: s for s in master.suppliers}
sold = {(a.supplier_id, a.material_id) for a in master.aliases}


def test_150_pos_with_unique_numbers() -> None:
    assert len(pos) == 150
    assert len({p.po_number for p in pos}) == 150


def test_same_seed_same_pos_different_seed_different_pos() -> None:
    assert generate_pos(master, seed=42) == pos
    assert generate_pos(master, seed=43) != pos


def test_one_to_eight_lines_numbered_from_one() -> None:
    for p in pos:
        assert 1 <= len(p.lines) <= 8
        assert [line.line_no for line in p.lines] == list(range(1, len(p.lines) + 1))


def test_every_line_is_a_material_the_supplier_sells() -> None:
    assert all((p.supplier_id, line.material_id) in sold for p in pos for line in p.lines)


def test_line_values_follow_master_data() -> None:
    for p in pos:
        for line in p.lines:
            assert line.unit == materials[line.material_id].unit
            assert line.criticality == materials[line.material_id].criticality
            assert line.currency == suppliers[p.supplier_id].currency
            assert line.quantity > 0
            assert line.unit_price > 0


def test_po_date_is_before_every_requested_date() -> None:
    assert all(p.po_date < line.requested_date for p in pos for line in p.lines)


def test_requested_dates_are_weekdays() -> None:
    assert all(line.requested_date.weekday() < 5 for p in pos for line in p.lines)


def test_written_files_load_back_equal(tmp_path: Path) -> None:
    write_pos(pos, tmp_path)
    loaded = [
        PurchaseOrder.model_validate_json(f.read_text())
        for f in sorted((tmp_path / "pos").glob("*.json"))
    ]
    assert loaded == pos

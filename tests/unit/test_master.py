from collections import Counter
from itertools import chain

from poagent.synth.master import load_master
from poagent.synth.profiles import QUIRKS

master = load_master()


def test_expected_counts() -> None:
    assert (len(master.materials), len(master.suppliers)) == (40, 12)


def test_ids_are_unique() -> None:
    assert len({m.material_id for m in master.materials}) == 40
    assert len({s.supplier_id for s in master.suppliers}) == 12


def test_aliases_point_to_existing_rows() -> None:
    materials = {m.material_id for m in master.materials}
    suppliers = {s.supplier_id for s in master.suppliers}
    assert all(a.material_id in materials and a.supplier_id in suppliers for a in master.aliases)


def test_every_material_has_one_to_three_aliases() -> None:
    per_material = Counter(a.material_id for a in master.aliases)
    assert {m.material_id for m in master.materials} == set(per_material)
    assert all(1 <= n <= 3 for n in per_material.values())


def test_supplier_item_codes_are_unique_per_supplier() -> None:
    pairs = [(a.supplier_id, a.supplier_item_code) for a in master.aliases]
    assert len(pairs) == len(set(pairs))


def test_quirks_cover_every_supplier() -> None:
    assert set(QUIRKS) == {s.supplier_id for s in master.suppliers}


def test_exactly_two_suppliers_write_month_first() -> None:
    assert sum(q.date_locale == "mdy" for q in QUIRKS.values()) == 2


def test_every_supplier_has_an_invented_order_address_without_its_id() -> None:
    emails = [s.email for s in master.suppliers]
    assert len(set(emails)) == 12 and all(e.endswith(".example") for e in emails)
    for s in master.suppliers:
        domain = s.email.split("@")[1]
        assert s.supplier_id.lower() not in domain and domain in s.sender_domains
        assert domain.split("-")[0].split(".")[0] in s.name.lower().replace(" ", "")


def test_a_sender_domain_belongs_to_one_supplier() -> None:
    domains = list(chain.from_iterable(s.sender_domains for s in master.suppliers))
    assert len(domains) == len(set(domains)) == 24

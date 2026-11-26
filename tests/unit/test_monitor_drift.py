"""Stage 12: the layout fingerprint, the drift rule, the detection delay, and "never loosens"."""

from typing import Any

import pytest
from _eval_fixtures import CFG

from poagent.learn import LearnState, demote
from poagent.models import ExceptionType, SupplierProfile
from poagent.monitor import (
    TrailLine,
    health,
    layout_detection_delay,
    layout_fingerprint,
    layout_similarity,
)
from poagent.results import HealthAlert

HEADER = """Muster Teile GmbH
Beleg-Nr.: AB-2027-{doc} Datum: {day}.03.2027
AUFTRAGSBESTÄTIGUNG
"""
FOOTER = """Nettosumme {net} EUR
Seite 1 von 1
"""
BLOCK = """Pos. {pos} · MT-{code} Menge: {qty} Stück
{name} Preis: {price} EUR je Stück
Liefertermin: {due}.04.2027
"""
TABLE_HEAD = "Pos. Art.-Nr. Bezeichnung Menge Preis Liefertermin\n"
ROW = "{pos} MT-{code} {name} {qty} Stück {price} EUR je Stück {due}.04.2027\n"


def doc_text(row: str, n: int, names: tuple[str, ...]) -> str:
    """A synthetic confirmation; `n` changes every number, `names` the item names."""
    head = HEADER.format(doc=10000 + 7 * n, day=10 + n % 9)
    items = "".join(
        row.format(
            pos=i + 1,
            code=1000 + n + i,
            name=name,
            qty=100 * (n + i),
            price=f"{n},5{i}",
            due=10 + i,
        )
        for i, name in enumerate(names)
    )
    table = TABLE_HEAD if row == ROW else ""
    return head + table + items + FOOTER.format(net=f"{n}.250,00")


def two_column(n: int, names: tuple[str, ...] = ("Karton", "Folie")) -> str:
    return doc_text(BLOCK, n, names)


def table(n: int, names: tuple[str, ...] = ("Karton", "Folie")) -> str:
    return doc_text(ROW, n, names)


def fp(text: str) -> frozenset[str]:
    return layout_fingerprint(text)


LIMIT = CFG.monitoring.layout_drift_similarity


def test_same_template_with_other_numbers_and_names_has_the_same_fingerprint() -> None:
    assert fp(two_column(1)) == fp(two_column(8, names=("Europalette", "Schaumstoff")))
    assert fp(table(2)) == fp(table(9, names=("Band", "Beutel")))


def test_more_item_lines_keep_the_template_similar() -> None:
    longer = two_column(3, names=("Karton", "Folie", "Band", "Beutel"))
    assert layout_similarity(fp(two_column(1)), fp(longer)) == 1.0  # repeated blocks add nothing


def test_a_different_layout_from_the_same_supplier_is_dissimilar() -> None:
    assert layout_similarity(fp(two_column(1)), fp(table(1))) < LIMIT


def test_line_shapes_ignore_lost_spaces() -> None:
    """OCR-like space loss inside a line keeps the line tokens; line starts are not robust to it."""
    squeezed = "\n".join(x.replace(" ", "") for x in two_column(1).splitlines())
    lines = {t for t in fp(two_column(1)) if t.startswith("line:")}
    assert lines == {t for t in fp(squeezed) if t.startswith("line:")}


@pytest.mark.parametrize(
    ("a", "b", "similarity"),
    [
        (frozenset({"x", "y"}), frozenset({"x", "y"}), 1.0),
        (frozenset({"x", "y"}), frozenset({"y", "z"}), 1 / 3),
        (frozenset({"x"}), frozenset({"z"}), 0.0),
        (frozenset(), frozenset(), 1.0),
    ],
)
def test_similarity_is_jaccard(a: frozenset[str], b: frozenset[str], similarity: float) -> None:
    assert layout_similarity(a, b) == pytest.approx(similarity)
    assert layout_similarity(b, a) == pytest.approx(similarity)


def ln(seq: int, week: int, text: str | None, supplier: str = "S03", **kw: Any) -> TrailLine:
    values: dict[str, Any] = {
        "seq": seq,
        "week": week,
        "case_id": f"c{seq:03d}",
        "supplier_id": supplier,
        "auto": False,
        "human_action": "accepted",
        "seconds": 10.0,
        "confidence": 0.9,
        "read_ok": True,
        "fingerprint": tuple(sorted(fp(text))) if text is not None else None,
    }
    return TrailLine(**(values | kw))


def baseline(supplier: str = "S03", start: int = 0) -> list[TrailLine]:
    """Four documents in the supplier's first four weeks, all two-column."""
    return [ln(start + i, i + 1, two_column(i), supplier, layout="two_column") for i in range(4)]


def drift(lines: list[TrailLine]) -> list[HealthAlert]:
    return [a for a in health(lines, CFG).alerts if a.rule == "layout_drift"]


def test_two_changed_documents_in_a_row_raise_one_alert_with_their_cases() -> None:
    later = [ln(10 + i, 5 + i, table(10 + i), layout="table") for i in range(4)]
    result = health(baseline() + later, CFG)
    (alert,) = [a for a in result.alerts if a.rule == "layout_drift"]
    assert (alert.week, alert.supplier_id, alert.case_ids) == (6, "S03", ["c010", "c011"])
    assert "2 documents in a row match none of the 4 baseline layouts" in alert.text
    assert result.layout_change_detected_after_cases == 1  # changed at c010, alert at c011


def test_a_similar_document_resets_the_streak() -> None:
    later = [ln(10, 5, table(10)), ln(11, 5, two_column(11)), ln(12, 6, table(12))]
    assert drift(baseline() + later) == []


def test_documents_without_a_text_layer_neither_count_nor_reset() -> None:
    later = [ln(10, 5, table(10)), ln(11, 5, None), ln(12, 6, table(12))]
    (alert,) = drift(baseline() + later)
    assert alert.case_ids == ["c010", "c012"]


def test_the_streak_is_per_supplier() -> None:
    other = baseline("S07", start=100)
    later = [
        ln(10, 5, table(10)),
        ln(11, 5, two_column(11), "S07"),  # S07 is on its own template: no reset for S03
        ln(12, 6, table(12), "S07"),  # one drift for S07 is below min_docs
        ln(13, 6, table(13)),
    ]
    (alert,) = drift(baseline() + other + later)
    assert (alert.supplier_id, alert.case_ids) == ("S03", ["c010", "c013"])


def test_baseline_documents_are_never_judged_and_no_baseline_means_no_rule() -> None:
    mixed = [ln(0, 1, two_column(0)), ln(1, 2, table(1)), ln(2, 3, table(2))]
    assert drift(mixed) == []
    no_text = [ln(i, i + 1, None) for i in range(4)] + [ln(10 + i, 6, table(i)) for i in range(3)]
    assert drift(no_text) == []


def alert_of(rule: str, supplier: str = "S03") -> HealthAlert:
    return HealthAlert(week=5, supplier_id=supplier, rule=rule, text="", case_ids=[])


@pytest.mark.parametrize(
    ("change", "located", "delay"),
    [
        (None, [(alert_of("layout_drift"), 40)], None),
        (("S03", 30), [], None),
        (("S03", 30), [(alert_of("edit_rate_jump"), 31)], None),  # only the drift rule counts
        (("S03", 30), [(alert_of("layout_drift", "S05"), 31)], None),  # another supplier
        (("S03", 30), [(alert_of("layout_drift"), 29)], None),  # before the change: false alarm
        (("S03", 30), [(alert_of("layout_drift"), 45), (alert_of("layout_drift"), 38)], 8),
    ],
)
def test_detection_delay(
    change: tuple[str, int] | None, located: list[tuple[HealthAlert, int]], delay: int | None
) -> None:
    assert layout_detection_delay(change, located) == delay


def test_monitoring_never_loosens_anything() -> None:
    """`health` changes nothing it reads; the replay's only reaction to an alert is `demote`."""
    lines = baseline() + [
        ln(10 + i, 5 + i, table(10 + i), human_action="edited") for i in range(30)
    ]
    before = [x.model_copy(deep=True) for x in lines]
    alerts = health(lines, CFG).alerts
    assert alerts and lines == before
    modes = {x: "auto" for x in ExceptionType}
    state = LearnState(profiles={"S03": SupplierProfile(supplier_id="S03", mode=modes)})
    for alert in alerts:
        state, events = demote(state, "S03", list(ExceptionType), alert.rule, alert.week)
        assert {e.kind for e in events} <= {"demote"}
    assert set(state.profiles["S03"].mode.values()) == {"review"}

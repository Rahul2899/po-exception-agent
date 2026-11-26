"""Fault injection: seeded, nested by rate, and each kind has its documented effect on verify."""

from collections import defaultdict

from poagent.eval.faults import FAULT_FIELDS, FAULT_KINDS, Fault, FaultyExtractor, _seed, corrupt
from poagent.models import (
    ConfirmationExtract,
    ConfirmationLine,
    Evidence,
    ExtractedField,
    RawDocument,
)
from poagent.verify import verify_extract

ROWS = [
    ("VK-1001", "100", "1,250", "12.04.2027"),
    ("VK-1002", "250", "2,400", "19.04.2027"),
    ("VK-1003", "40", "9,900", "26.04.2027"),
]
TEXT = "\n".join(f"Pos {i} {c} {q} Stk {p} EUR {d}" for i, (c, q, p, d) in enumerate(ROWS, 1))


def _field(value: str, quote: str) -> ExtractedField:
    return ExtractedField(value=value, evidence=Evidence(quote=quote))


def _line(i: int) -> ConfirmationLine:
    code, qty, price, date = ROWS[i]
    empty = ExtractedField(value=None, evidence=None)
    return ConfirmationLine(
        supplier_item_code=_field(code, code),
        description=empty,
        quantity=_field(qty, qty),
        unit=_field("Stk", "Stk"),
        unit_price=_field(price, price),
        currency=empty,
        delivery_date=_field(date, date),
        split_deliveries=[],
        po_line_ref=empty,
    )


def make_extract(n_lines: int = 3) -> ConfirmationExtract:
    empty = ExtractedField(value=None, evidence=None)
    return ConfirmationExtract(
        doc_id="d1",
        po_number=empty,
        supplier_name=empty,
        confirmation_date=empty,
        language="de",
        lines=[_line(i) for i in range(n_lines)],
        notes=[],
    )


def _samples() -> dict[str, list[tuple[Fault, ConfirmationExtract, ConfirmationExtract]]]:
    """Every fault from 60 seeds at rate 1.0, with the original and the damaged extract."""
    found: dict[str, list[tuple[Fault, ConfirmationExtract, ConfirmationExtract]]]
    found = defaultdict(list)
    original = make_extract()
    for seed in range(60):
        damaged, faults = corrupt(original, 1.0, seed)
        for fault in faults:
            found[fault.kind].append((fault, original, damaged))
    return found


SAMPLES = _samples()


def _field_of(extract: ConfirmationExtract, fault: Fault) -> ExtractedField:
    field: ExtractedField = getattr(extract.lines[fault.line], fault.field)
    return field


# min_quote=0 switches the bare-number rule off: here only the quote text decides.
def _verified(damaged: ConfirmationExtract, fault: Fault) -> bool:
    evidence = _field_of(verify_extract(damaged, TEXT, min_quote=0), fault).evidence
    return bool(evidence and evidence.verified)


def test_rate_zero_changes_nothing_and_rate_one_hits_every_present_field() -> None:
    original = make_extract()
    same, none = corrupt(original, 0.0, 5)
    assert same == original and none == []
    _, every = corrupt(original, 1.0, 5)
    assert len(every) == 3 * len(FAULT_FIELDS)


def test_the_original_extract_is_never_modified() -> None:
    original = make_extract()
    before = original.model_dump()
    corrupt(original, 1.0, 3)
    assert original.model_dump() == before


def test_same_seed_same_damage_different_seed_different_damage() -> None:
    original = make_extract()
    assert corrupt(original, 0.5, 7) == corrupt(original, 0.5, 7)
    assert corrupt(original, 0.5, 7)[0] != corrupt(original, 0.5, 8)[0]


def test_damage_at_a_lower_rate_is_a_subset_of_damage_at_a_higher_rate() -> None:
    original = make_extract()
    for seed in range(20):
        low = {tuple(f) for f in corrupt(original, 0.3, seed)[1]}
        high = {tuple(f) for f in corrupt(original, 0.6, seed)[1]}
        assert low <= high


def test_every_kind_occurs() -> None:
    assert set(SAMPLES) == set(FAULT_KINDS)


def test_digit_misread_changes_one_digit_and_leaves_the_quote_so_it_no_longer_verifies() -> None:
    for fault, original, damaged in SAMPLES["digit_misread"]:
        before, after = _field_of(original, fault), _field_of(damaged, fault)
        assert before.value is not None and after.value is not None
        changed = [(a, b) for a, b in zip(before.value, after.value, strict=True) if a != b]
        assert len(changed) == 1 and all(c.isdigit() for c in changed[0])
        assert after.evidence == before.evidence
        assert not _verified(damaged, fault)


def test_hallucinated_has_a_new_value_and_a_quote_that_is_not_in_the_document() -> None:
    for fault, original, damaged in SAMPLES["hallucinated"]:
        before, after = _field_of(original, fault), _field_of(damaged, fault)
        assert after.value != before.value and after.evidence is not None
        assert after.evidence.quote != (before.evidence.quote if before.evidence else "")
        assert "".join(after.evidence.quote.split()) not in "".join(TEXT.split())
        assert not _verified(damaged, fault)


def test_swapped_takes_value_and_real_quote_from_another_line_so_it_verifies() -> None:
    for fault, original, damaged in SAMPLES["swapped"]:
        after = _field_of(damaged, fault)
        donors = [
            _field_of(original, Fault(kind="swapped", line=j, field=fault.field))
            for j in range(3)
            if j != fault.line
        ]
        assert after.value in {d.value for d in donors}
        assert after.value != _field_of(original, fault).value
        assert _verified(damaged, fault)  # undetectable by verification


def test_dropped_removes_value_and_evidence() -> None:
    for fault, _, damaged in SAMPLES["dropped"]:
        assert _field_of(damaged, fault) == ExtractedField(value=None, evidence=None)


def test_a_value_without_digits_is_never_misread() -> None:
    units = [f for kind in SAMPLES.values() for f, _, _ in kind if f.field == "unit"]
    assert units and all(f.kind != "digit_misread" for f in units)


def test_a_single_line_document_cannot_swap() -> None:
    original = make_extract(1)
    kinds = {f.kind for seed in range(60) for f in corrupt(original, 1.0, seed)[1]}
    assert "swapped" not in kinds and kinds


def _doc() -> RawDocument:
    return RawDocument(doc_id="d1", email_text=TEXT, attachment_text="")


class _Inner:
    name = "inner"

    def __init__(self, passes: int = 1) -> None:
        self.passes = passes

    def extract(self, doc: RawDocument) -> list[ConfirmationExtract]:
        return [make_extract()] * self.passes


def test_faulty_extractor_returns_two_independent_passes_and_remembers_the_faults() -> None:
    faulty = FaultyExtractor(_Inner(), 0.5, seed=3)
    first, second = faulty.extract(_doc())
    assert faulty.name == "inner+faults@0.5"
    assert first != second  # independent seeds per pass
    seeds = [_seed(3, "d1", k) for k in (0, 1)]
    assert faulty.faults["d1"] == [corrupt(make_extract(), 0.5, s)[1] for s in seeds]
    assert faulty.passes["d1"] == [first, second]


def test_faulty_extractor_is_deterministic_and_depends_on_the_document_id() -> None:
    a = FaultyExtractor(_Inner(), 0.5, seed=3).extract(_doc())
    b = FaultyExtractor(_Inner(), 0.5, seed=3).extract(_doc())
    other = FaultyExtractor(_Inner(), 0.5, seed=3).extract(
        _doc().model_copy(update={"doc_id": "d2"})
    )
    assert a == b and a != other


def test_faulty_extractor_uses_each_pass_of_a_two_pass_inner_extractor() -> None:
    two = FaultyExtractor(_Inner(passes=2), 0.0).extract(_doc())
    assert two == [make_extract(), make_extract()]


def test_faulty_extractor_passes_on_a_failed_extraction() -> None:
    class Failing(_Inner):
        def extract(self, doc: RawDocument) -> list[ConfirmationExtract]:
            return []

    assert FaultyExtractor(Failing(), 1.0).extract(_doc()) == []

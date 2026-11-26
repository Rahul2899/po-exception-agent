"""Controlled extraction faults for the stress test (simulated, not real model errors).

`corrupt` damages some fields of one extract; `FaultyExtractor` wraps any extractor and hands the
pipeline two independently damaged passes. Everything is seeded from the document id, so a run
repeats exactly, and a higher fault rate damages a superset of the fields a lower rate damages.
"""

import hashlib
import re
from collections.abc import Callable
from random import Random
from typing import Literal

from pydantic import BaseModel

from poagent.extract import Extractor
from poagent.models import ConfirmationExtract, Evidence, ExtractedField, RawDocument

FaultKind = Literal["digit_misread", "hallucinated", "swapped", "dropped"]
FAULT_KINDS: tuple[FaultKind, ...] = ("digit_misread", "hallucinated", "swapped", "dropped")
FAULT_FIELDS = ("quantity", "unit_price", "delivery_date", "unit", "supplier_item_code")
_UNITS = ("Stk", "kg", "t", "pcs", "m", "St.")


class Fault(BaseModel):
    """One damaged field: what kind of damage, on which confirmation line (0-based), which field."""

    kind: FaultKind
    line: int
    field: str


def _squash(text: str | None) -> str:
    return "".join((text or "").split()).casefold()


def _digit_misread(
    name: str, field: ExtractedField, donors: list[ExtractedField], rng: Random
) -> ExtractedField:
    """One digit changes; the quote stays as copied, so it no longer contains the value."""
    value = field.value or ""
    spot = rng.choice([k for k, char in enumerate(value) if char.isdigit()])
    digit = rng.choice([d for d in "0123456789" if d != value[spot]])
    evidence = field.evidence.model_copy() if field.evidence else None
    return ExtractedField(value=value[:spot] + digit + value[spot + 1 :], evidence=evidence)


def _plausible_number(name: str, width: int, rng: Random) -> int:
    """A number of this digit width that fits the field (months 1 to 12, years 2026 to 2028)."""
    if name == "delivery_date" and width <= 2:
        return rng.randint(1, 12)
    if name == "delivery_date" and width == 4:
        return rng.randint(2026, 2028)
    return rng.randint(10 ** (width - 1) if width > 1 else 0, 10**width - 1)


def _hallucinated(
    name: str,
    field: ExtractedField,
    donors: list[ExtractedField],
    rng: Random,
) -> ExtractedField:
    """A plausible new value and an invented quote (the real quote with the value swapped in)."""
    old = field.value or ""
    runs = list(re.finditer(r"\d+", old))
    if name == "unit":
        new = rng.choice([u for u in _UNITS if u.casefold() != old.casefold()])
    elif not runs:
        new = f"{old}7"
    else:
        run = rng.choice(runs)
        digits = run.group()
        while digits == run.group():
            digits = str(_plausible_number(name, len(run.group()), rng)).zfill(len(run.group()))
        new = old[: run.start()] + digits + old[run.end() :]
    quote = field.evidence.quote if field.evidence else old
    has_context = old in quote and quote != old
    invented = quote.replace(old, new, 1) if has_context else f"{name} {new}"
    return ExtractedField(value=new, evidence=Evidence(quote=invented))


def _swapped(
    name: str, field: ExtractedField, donors: list[ExtractedField], rng: Random
) -> ExtractedField:
    """The value and the real quote of the same field on another line: the quote verifies."""
    taken = rng.choice(donors).model_copy(deep=True)
    if taken.evidence:
        taken.evidence.verified = False
    return taken


def _dropped(
    name: str, field: ExtractedField, donors: list[ExtractedField], rng: Random
) -> ExtractedField:
    return ExtractedField(value=None, evidence=None)


_APPLY: dict[FaultKind, Callable[..., ExtractedField]] = {
    "digit_misread": _digit_misread,
    "hallucinated": _hallucinated,
    "swapped": _swapped,
    "dropped": _dropped,
}


def _options(field: ExtractedField, donors: list[ExtractedField]) -> list[FaultKind]:
    """The fault kinds that can change this field (a value without digits cannot be misread)."""
    options: list[FaultKind] = ["hallucinated", "dropped"]
    if any(char.isdigit() for char in field.value or ""):
        options.insert(0, "digit_misread")
    if donors:
        options.insert(-1, "swapped")
    return options


def corrupt(
    extract: ConfirmationExtract, rate: float, seed: int
) -> tuple[ConfirmationExtract, list[Fault]]:
    """Damage each present decision field with probability `rate`; return the copy and the faults.

    The draws for every field are consumed whatever the rate, so the damage at a lower rate is a
    subset of the damage at a higher rate (same seed), which keeps rate comparisons low-noise.
    """
    rng = Random(seed)  # noqa: S311  seeded simulation, not security
    damaged = extract.model_copy(deep=True)
    faults: list[Fault] = []
    for i, line in enumerate(damaged.lines):
        for name in FAULT_FIELDS:
            field: ExtractedField = getattr(extract.lines[i], name)
            hit, pick = rng.random(), rng.random()
            sub = Random(rng.getrandbits(64))  # noqa: S311  seeded simulation, not security
            if field.value is None or hit >= rate:
                continue
            donors = [
                other
                for j, row in enumerate(extract.lines)
                if j != i and (other := getattr(row, name)).value is not None
                if _squash(other.value) != _squash(field.value)
            ]
            options = _options(field, donors)
            kind = options[int(pick * len(options))]
            setattr(line, name, _APPLY[kind](name, field, donors, sub))
            faults.append(Fault(kind=kind, line=i, field=name))
    return damaged, faults


def _seed(base: int, doc_id: str, pass_no: int) -> int:
    """A stable seed per (base seed, document, pass); never Python's randomised hash()."""
    digest = hashlib.sha256(f"{base}|{doc_id}|{pass_no}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


class FaultyExtractor:
    """Wraps an extractor and returns two independently damaged passes of its reading."""

    def __init__(self, inner: Extractor, rate: float, seed: int = 0) -> None:
        self.inner, self.rate, self.seed = inner, rate, seed
        self.name = f"{inner.name}+faults@{rate}"
        self.passes: dict[str, list[ConfirmationExtract]] = {}  # doc id -> damaged passes
        self.faults: dict[str, list[list[Fault]]] = {}  # doc id -> faults of pass A, pass B

    def extract(self, doc: RawDocument) -> list[ConfirmationExtract]:
        """Two damaged passes; an empty list when the inner extractor found nothing."""
        base = self.inner.extract(doc)
        if not base:
            return []
        sources = [base[0], base[1] if len(base) > 1 else base[0]]
        damaged = [
            corrupt(e, self.rate, _seed(self.seed, doc.doc_id, k)) for k, e in enumerate(sources)
        ]
        self.passes[doc.doc_id] = [extract for extract, _ in damaged]
        self.faults[doc.doc_id] = [faults for _, faults in damaged]
        return self.passes[doc.doc_id]

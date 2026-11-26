"""Stage 5: pair confirmation lines with PO lines, one to one. Pure: no I/O, no globals."""

from decimal import Decimal
from typing import Literal

import numpy as np
from rapidfuzz import fuzz
from rapidfuzz.utils import default_process
from scipy.optimize import linear_sum_assignment

from poagent.config import Config
from poagent.models import Alias, LineMatch, Material, NormalisedLine, POLine, PurchaseOrder
from poagent.synth.master import Master

Method = Literal["ref", "code", "alias", "fuzzy", "none"]
# A better method always beats a better score: the rank dominates the 0..1 score and tie-break.
_RANK: dict[Method, int] = {"ref": 4, "code": 3, "alias": 2, "fuzzy": 1, "none": 0}


def _similar(a: str, b: str) -> tuple[float, float]:
    """Token-set score (0-100) with plain similarity as the tie-break between near-equal names."""
    return (
        fuzz.token_set_ratio(a, b, processor=default_process),
        fuzz.ratio(a, b, processor=default_process),
    )


def _same_magnitude(nl: NormalisedLine, po_line: POLine) -> bool:
    """A fuzzy match must not pair 31 t with 31 000 pieces: quantities within a factor of ten."""
    quantity = nl.quantity or sum((q for q, _ in nl.parts if q is not None), Decimal(0))
    if not quantity or nl.unit != po_line.unit:
        return True
    return po_line.quantity / 10 <= quantity <= po_line.quantity * 10


def _pair(
    nl: NormalisedLine, po_line: POLine, aliases: list[Alias], cfg: Config
) -> tuple[Method, float]:
    """How does this confirmation line point at this PO line: reference, code, alias, wording?"""
    if nl.po_line_ref == po_line.line_no:
        return "ref", 1.0
    mine = [a for a in aliases if a.material_id == po_line.material_id]
    code = (nl.supplier_item_code or "").casefold()
    if code and any(a.supplier_item_code.casefold() == code for a in mine):
        return "code", 1.0
    wording = (nl.description or "").casefold()
    if wording and any(a.supplier_description.casefold() == wording for a in mine):
        return "alias", 1.0
    names = [po_line.description] + [a.supplier_description for a in mine]
    score = max((_similar(nl.description or "", n)[0] for n in names), default=0)
    if wording and score >= cfg.matching.fuzzy_min_score and _same_magnitude(nl, po_line):
        return "fuzzy", score / 100
    return "none", 0.0


def _weight(nl: NormalisedLine, po_line: POLine, pair: tuple[Method, float]) -> float:
    """Assignment weight; equal quantity breaks ties between PO lines of the same material."""
    method, score = pair
    return _RANK[method] * 10 + score + 0.5 * (nl.quantity == po_line.quantity and method != "none")


def _named_material(
    nl: NormalisedLine, aliases: list[Alias], materials: list[Material], cfg: Config
) -> str | None:
    """The material the supplier's code or wording points to, whatever the PO line says."""
    code = (nl.supplier_item_code or "").casefold()
    wording = (nl.description or "").casefold()
    for alias in aliases:
        if code and alias.supplier_item_code.casefold() == code:
            return alias.material_id
    for alias in aliases:
        if wording and alias.supplier_description.casefold() == wording:
            return alias.material_id
    if not wording:
        return None
    names = [(m.description_de, m.material_id) for m in materials]
    names += [(m.description_en, m.material_id) for m in materials]
    names += [(a.supplier_description, a.material_id) for a in aliases]
    scored = [(_similar(nl.description or "", name), material_id) for name, material_id in names]
    (score, _), material_id = max(scored)
    return material_id if score >= cfg.matching.fuzzy_min_score else None


def match_lines(
    lines: list[NormalisedLine], po: PurchaseOrder, master: Master, cfg: Config
) -> list[LineMatch]:
    """One LineMatch per confirmation line, then one per PO line nobody confirmed."""
    aliases = [a for a in master.aliases if a.supplier_id == po.supplier_id]
    pairs: list[list[tuple[Method, float]]] = []
    weights = np.zeros((len(lines), len(po.lines)))
    for i, nl in enumerate(lines):
        pairs.append([_pair(nl, pl, aliases, cfg) for pl in po.lines])
        for j, pl in enumerate(po.lines):
            weights[i, j] = _weight(nl, pl, pairs[i][j])
    rows, cols = linear_sum_assignment(weights, maximize=True)
    chosen = {int(i): int(j) for i, j in zip(rows, cols, strict=True) if pairs[i][j][0] != "none"}
    result = []
    for i, nl in enumerate(lines):
        method, score = pairs[i][chosen[i]] if i in chosen else ("none", 0.0)
        po_line_no = po.lines[chosen[i]].line_no if i in chosen else None
        named = _named_material(nl, aliases, master.materials, cfg)
        result.append(
            LineMatch(
                confirmation_index=nl.index,
                po_line_no=po_line_no,
                method=method,
                score=score,
                named_material_id=named,
            )
        )
    taken = set(chosen.values())
    for j, pl in enumerate(po.lines):
        if j not in taken:
            result.append(
                LineMatch(confirmation_index=None, po_line_no=pl.line_no, method="none", score=0.0)
            )
    return result


def other_supplier(name: str, po: PurchaseOrder, master: Master, cfg: Config) -> str | None:
    """The master-data supplier a document name clearly points to, if it is not the PO's.
    A name that resembles no supplier is no evidence either way: None.
    """
    score, supplier = max(
        ((_similar(name, s.name)[0], s) for s in master.suppliers), key=lambda pair: pair[0]
    )
    if score < cfg.matching.fuzzy_min_score or supplier.supplier_id == po.supplier_id:
        return None
    return supplier.name

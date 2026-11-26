"""Result shapes of the stress test (fault injection). Every rate is an Interval with counts."""

from pydantic import BaseModel

from poagent.results import Interval


class ConfigRow(BaseModel):
    """One safeguard configuration at one fault rate, scored against truth."""

    config: str
    auto_accept_rate: Interval  # auto-accepted lines over all lines
    unsafe_route: Interval  # auto-accepted lines whose true route is not auto_accept
    wrong_value: Interval  # auto-accepted lines with a wrong quantity, price, date or PO line
    unsafe_any: Interval  # auto-accepted lines that are either of the two
    corrupted_caught: Interval  # at-risk corrupted lines sent to a human (not auto-accepted)
    corrupted_wrong: Interval  # at-risk corrupted lines auto-accepted with a wrong value
    caught_by_kind: dict[str, Interval]  # the same, per fault kind (a line counts for each kind)
    value_weighted_unsafe: float  # money wrongly accepted (stake or value error) / money accepted
    worst_miss: str | None  # the wrong auto-accept with the largest money error


class RateRow(BaseModel):
    """Everything measured at one fault rate."""

    rate: float
    n_lines: int  # lines scored (truth lines plus invented extras)
    faults_injected: dict[str, int]  # by kind, both passes
    lines_corrupted: int  # lines with at least one fault in pass A (the pass decisions rest on)
    lines_at_risk: int  # corrupted lines the fault-free system auto-accepts
    configs: list[ConfigRow]
    catch_breakdown: dict[str, int]  # full system, caught at-risk lines, first safeguard that fires
    signals_fired: dict[str, int]  # full system, at-risk lines, how many each safeguard flags
    slipped: dict[str, int]  # full system, at-risk lines auto-accepted: all, wrong, disagreed, both
    reproduction_mismatches: int  # cases where re-deciding the full system differs from its run


class StressResult(BaseModel):
    split: str
    extractor: str  # the fault-free extractor that was damaged
    n_docs: int
    seed: int
    rates: list[RateRow]

"""Result schemas produced by eval, replay and monitoring, and read by reports and the web app."""

from typing import Literal

from pydantic import BaseModel

from poagent.models import SupplierProfile


class Interval(BaseModel):
    """A rate with its counts and a 95% Wilson interval. Every rate in a report uses this."""

    k: int
    n: int
    rate: float
    low: float
    high: float


class ExceptionStats(BaseModel):
    exception: str
    tp: int
    fp: int
    fn: int
    precision: Interval | None
    recall: Interval | None


class RiskPoint(BaseModel):
    threshold: float
    coverage: float  # share of lines auto-accepted at this threshold
    error_rate: float  # unsafe share among them
    n_auto: int


class CalibrationBin(BaseModel):
    low: float
    high: float
    predicted: float
    observed: float
    n: int


class BaselineRow(BaseModel):
    name: str
    unsafe_auto_accept: Interval
    auto_accept_rate: Interval
    exception_recall: Interval


class FailureCase(BaseModel):
    case_id: str
    line: int | None
    expected: str
    got: str
    reason: str
    snippet: str


class TargetCheck(BaseModel):
    name: str
    target: str
    outcome: Literal["met", "point_estimate_met_not_proven", "missed"]
    detail: str


class ScanComparison(BaseModel):
    """Same documents as clean text and as degraded scans (twins): how much does a scan cost?"""

    n_pairs: int
    ocr_engine: str
    clean_field_accuracy: Interval
    scan_field_accuracy: Interval
    clean_route_accuracy: Interval
    scan_route_accuracy: Interval
    scan_unsafe_auto_accept: Interval
    scan_sent_to_human: Interval  # scans routed to a human because OCR was unreliable


class ModelRow(BaseModel):
    """One model family on the same eval (needs an API key to produce real numbers)."""

    model: str
    status: Literal["measured", "not_run"]
    reason: str  # why not run, if so
    field_accuracy: Interval | None = None
    unsafe_auto_accept: Interval | None = None
    cost_usd_per_doc: float | None = None
    p50_ms: float | None = None


class EvalResult(BaseModel):
    split: str
    extractor: str
    n_docs: int
    n_lines: int
    field_accuracy: dict[str, Interval]
    line_match_accuracy: Interval
    route_accuracy: Interval
    unsafe_auto_accept: Interval
    # documents with an unsafe line / documents with an auto-accepted line (lines are clustered)
    unsafe_documents: Interval | None = None
    unsafe_by_exception: dict[str, int] = {}  # unsafe lines per true exception type
    value_weighted_unsafe: float  # money wrongly auto-accepted / money auto-accepted
    wrong_value_auto_accept: Interval | None = None  # auto-accepted lines read wrongly
    worst_miss: str | None
    auto_accept_rate: Interval
    exception_stats: list[ExceptionStats]
    confusion: dict[str, dict[str, int]]  # true route -> predicted route -> count
    risk_coverage: list[RiskPoint]
    calibration: list[CalibrationBin]
    injection_no_effect: Interval | None
    draft_check_pass: Interval | None
    baselines: list[BaselineRow]
    minutes_saved_per_doc: float  # an estimate from assumed minutes per action
    cost_usd: float
    p50_ms: float
    p95_ms: float
    failures: list[FailureCase]
    targets: list[TargetCheck]
    scan_comparison: ScanComparison | None = None
    model_comparison: list[ModelRow] = []
    # the same split evaluated with the supplier profiles learned in the dev replay; on the test
    # split this is out-of-sample, on dev it is in-sample (optimistic): the report says which
    with_learned_profiles: "EvalResult | None" = None


class WeekPoint(BaseModel):
    week: int
    n_lines: int
    auto_accept_rate: Interval
    unsafe_auto_accept: Interval  # this week only
    cumulative_unsafe: Interval
    promotions: int
    demotions: int


class LearnEvent(BaseModel):
    week: int
    supplier_id: str
    kind: Literal["promote", "demote", "profile_change", "rejected"]
    exception: str | None
    reason: str


class ToleranceProposal(BaseModel):
    """A proposed per-material price tolerance from accepted deviations. Never auto-applied."""

    material_id: str
    current_pct: float
    proposed_pct: float
    n_accepted_deviations: int
    gate_passed: bool  # replay of the frozen sets shows no new unsafe auto-accept
    status: Literal["rejected_by_gate", "awaiting_human", "approved", "not_enough_evidence"]
    reason: str


class ReplayResult(BaseModel):
    split: str
    runs: dict[str, list[WeekPoint]]  # key: operator error rate, e.g. "0%", "2%", "5%"
    events: list[LearnEvent]
    proposals: list[ToleranceProposal] = []
    learned_profiles: dict[str, SupplierProfile] = {}  # end state at the realistic operator rate


class HealthWeek(BaseModel):
    week: int
    auto_accept_rate: float
    edit_rate: float
    post_accept_changes: float
    calibration_gap: float  # points: predicted minus observed accuracy


class HealthAlert(BaseModel):
    week: int
    supplier_id: str | None
    rule: str
    text: str
    case_ids: list[str]


class HealthResult(BaseModel):
    weeks: list[HealthWeek]
    alerts: list[HealthAlert]
    layout_change_detected_after_cases: int | None  # cases between the change and the alert

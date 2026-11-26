"""Typed view of config.yaml. A typo or out-of-range value fails at startup, not mid-run."""

from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

Rate = Annotated[float, Field(ge=0, le=1)]
NonNegative = Annotated[Decimal, Field(ge=0)]
Days = Annotated[int, Field(ge=0)]
Count = Annotated[int, Field(ge=1)]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Llm(_Section):
    base_url: str
    timeout_s: Count
    max_retries: Days
    cache_dir: str
    min_interval_s: float = Field(ge=0)
    rate_limit_wait_s: float = Field(gt=0)
    max_rate_limit_retries: Days


class Models(_Section):
    extract_primary: str
    extract_secondary: str
    draft: str


class Budget(_Section):
    max_api_spend_eur: NonNegative


class Tolerances(_Section):
    price_pct: NonNegative
    price_abs_line_eur: NonNegative
    date_late_working_days: Days
    date_max_delay_days: dict[Literal["A", "B", "C"], Days]


class Dates(_Section):
    kw_default_weekday: Literal["monday", "friday"]  # day recorded for "KW 14"
    default_locale: Literal["dmy", "mdy"]


class Routing(_Section):
    auto_accept_min_confidence: Rate


class Suggest(_Section):
    history_window: Count


class Learning(_Section):
    start_mode: Literal["review", "auto"]
    promote_min_cases: Count
    promote_max_edit_rate: Rate
    audit_sample_rate: Rate
    rule_proposal_min_repeats: Count
    tolerance_proposal_min_cases: Count
    tolerance_proposal_max_pct: Rate


class Monitoring(_Section):
    baseline_weeks: Count
    min_cases: Count
    edit_rate_jump_factor: float = Field(gt=1)
    calibration_gap_points: float = Field(gt=0)
    layout_drift_similarity: Rate
    layout_drift_min_docs: Count
    rubber_stamp_seconds: float = Field(gt=0)


class Matching(_Section):
    fuzzy_min_score: Annotated[int, Field(ge=0, le=100)]


class Units(_Section):
    equivalents: dict[str, str]
    conversions: dict[str, Decimal]  # "TNE->KG": 1000


class Data(_Section):
    seed: int
    root: str


class Extractor(_Section):
    mode: Literal["rule", "cached", "live"]
    record_dir: str


class Evaluation(_Section):
    operator_error_rates: list[Rate]
    unsafe_target: Rate
    recall_target: Rate
    precision_target: Rate
    extraction_accuracy_target: Rate
    draft_pass_target: Rate
    wilson_z: float = Field(gt=0)
    stress_rates: list[Rate]
    minutes_per_action: dict[str, float]


class Synth(_Section):
    dev_docs: Count
    test_docs: Count
    dev_seed: int
    test_seed: int
    stream_weeks: Count
    stream_start: str


class Ocr(_Section):
    engine: Literal["rapidocr"]
    min_confidence: Rate
    scan_dpi: Count


class Intake(_Section):
    max_upload_kb: Count


class Verify(_Section):
    min_quote_chars: Count  # a quote that is only a shorter number must occur once


class App(_Section):
    db_path: str
    uploads_dir: str
    workers: Count
    page_dpi: Count


class Feed(_Section):
    interval_s: float = Field(gt=0)  # one supplier email into the mailbox this often
    reply_after: Count  # messages between a query to a supplier and that supplier's reply
    seed_documents: Count  # a fresh store starts with this many documents ...
    seed_hours: float = Field(gt=0)  # ... received over this many past hours
    seed_demo: list[str]  # demo cases mixed into the seed for variety; the rest is the dev stream
    demo_every: Count  # in the feed, one demo case about every this many messages


class Autonomy(_Section):
    book_min_confidence: Rate  # an auto-accepted document is booked only at or above this
    mailbox_dir: str  # inbox/, processed/ and failed/ of the monitored mailbox
    outbox_dir: str  # queries the agent sends to suppliers (simulated)
    poll_s: float = Field(gt=0)  # how often the mailbox is checked
    read_timeout_s: float = Field(
        gt=0
    )  # a model read longer than this falls back to the rule reader


class Config(_Section):
    llm: Llm
    models: Models
    budget: Budget
    tolerances: Tolerances
    dates: Dates
    routing: Routing
    suggest: Suggest
    learning: Learning
    monitoring: Monitoring
    matching: Matching
    units: Units
    data: Data
    extractor: Extractor
    eval: Evaluation
    synth: Synth
    ocr: Ocr
    intake: Intake
    verify: Verify
    app: App
    feed: Feed
    autonomy: Autonomy


def load_config(path: Path | str = "config.yaml") -> Config:
    """Read and validate the config file; callers pass the result down, nothing is global."""
    return Config.model_validate(yaml.safe_load(Path(path).read_text()))

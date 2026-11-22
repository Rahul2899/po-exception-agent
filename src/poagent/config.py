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


class Monitoring(_Section):
    baseline_weeks: Count
    min_cases: Count
    edit_rate_jump_factor: float = Field(gt=1)
    calibration_gap_points: float = Field(gt=0)
    rubber_stamp_seconds: float = Field(gt=0)


class Matching(_Section):
    fuzzy_min_score: Annotated[int, Field(ge=0, le=100)]


class Units(_Section):
    equivalents: dict[str, str]
    conversions: dict[str, Decimal]  # "TNE->KG": 1000


class Data(_Section):
    seed: int
    root: str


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


def load_config(path: Path | str = "config.yaml") -> Config:
    """Read and validate the config file; callers pass the result down, nothing is global."""
    return Config.model_validate(yaml.safe_load(Path(path).read_text()))

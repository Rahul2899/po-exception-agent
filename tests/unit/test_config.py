from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from poagent.config import Config, load_config

CONFIG = Path(__file__).parents[2] / "config.yaml"


def raw() -> dict[str, Any]:
    return yaml.safe_load(CONFIG.read_text())


def test_real_config_loads() -> None:
    cfg = load_config(CONFIG)
    assert cfg.units.conversions["TNE->KG"] == 1000
    assert cfg.dates.kw_default_weekday == "friday"


def test_percent_stays_exact_decimal() -> None:
    assert load_config(CONFIG).tolerances.price_pct == Decimal("0.02")


def test_misspelled_key_is_rejected() -> None:
    data = raw()
    data["tolerances"]["price_prc"] = data["tolerances"].pop("price_pct")
    with pytest.raises(ValidationError):
        Config.model_validate(data)


@pytest.mark.parametrize(
    ("section", "key", "bad"),
    [
        ("tolerances", "price_pct", -0.01),
        ("routing", "auto_accept_min_confidence", 1.5),
        ("learning", "audit_sample_rate", -0.1),
        ("matching", "fuzzy_min_score", 101),
        ("dates", "kw_default_weekday", "sunday"),
    ],
)
def test_out_of_range_value_is_rejected(section: str, key: str, bad: object) -> None:
    data = raw()
    data[section][key] = bad
    with pytest.raises(ValidationError):
        Config.model_validate(data)

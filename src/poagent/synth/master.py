"""Load the master data CSVs (materials, suppliers, supplier aliases)."""

import csv
from pathlib import Path

from pydantic import BaseModel

from poagent.models import Alias, Material, Supplier


class Master(BaseModel):
    materials: list[Material]
    suppliers: list[Supplier]
    aliases: list[Alias]


def _rows[T: BaseModel](path: Path, model: type[T]) -> list[T]:
    with path.open(newline="", encoding="utf-8") as f:
        return [model.model_validate(row) for row in csv.DictReader(f)]


def load_master(root: Path | str = "data") -> Master:
    """Read data/master/*.csv into typed models; a bad row fails with its validation error."""
    d = Path(root) / "master"
    return Master(
        materials=_rows(d / "materials.csv", Material),
        suppliers=_rows(d / "suppliers.csv", Supplier),
        aliases=_rows(d / "aliases.csv", Alias),
    )

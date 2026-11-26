"""Stage 10: decision traces in SQLite. One trace per human action on one line."""

import sqlite3
from pathlib import Path

from poagent.models import DecisionTrace, ExceptionType

# Keys used in DecisionTrace.final_values (the model is frozen, so extra facts live here).
ROUTE, CASE, WEEK = "route", "case_id", "week"
FORCED = "forced_by_mode"  # "true": the rules said auto, the supplier's mode sent it to a human
MATERIAL, PRICE_PCT = "material_id", "price_pct"
DATE_KIND, SYSTEM_DATE, FINAL_DATE = "date_kind", "system_date", "final_date"
LOCALE = "locale_used"  # the date order the system used when it read the line


def exception_key(exceptions: list[ExceptionType]) -> str:
    """Stable text for a set of exception types (order does not matter)."""
    return ",".join(sorted(x.value for x in set(exceptions)))


class TraceStore:
    """Append-only store of decision traces; all SQL is parameterised."""

    def __init__(self, path: Path | str = ":memory:") -> None:
        self.db = sqlite3.connect(str(path))
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS traces (trace_id TEXT PRIMARY KEY,"
            " supplier_id TEXT NOT NULL, exception_key TEXT NOT NULL, body TEXT NOT NULL)"
        )

    def add(self, trace: DecisionTrace) -> None:
        """Store one trace; a duplicate trace_id raises sqlite3.IntegrityError."""
        with self.db:
            self.db.execute(
                "INSERT INTO traces VALUES (?, ?, ?, ?)",
                (
                    trace.trace_id,
                    trace.supplier_id,
                    exception_key(trace.exceptions),
                    trace.model_dump_json(),
                ),
            )

    def _load(self, sql: str, args: tuple[object, ...]) -> list[DecisionTrace]:
        return [DecisionTrace.model_validate_json(row[0]) for row in self.db.execute(sql, args)]

    def similar(
        self, supplier_id: str, exceptions: list[ExceptionType], limit: int
    ) -> list[DecisionTrace]:
        """The latest `limit` traces of this supplier with these exception types, newest first."""
        return self._load(
            "SELECT body FROM traces WHERE supplier_id = ? AND exception_key = ?"
            " ORDER BY rowid DESC LIMIT ?",
            (supplier_id, exception_key(exceptions), limit),
        )

    def by_supplier(self, supplier_id: str) -> list[DecisionTrace]:
        """Every trace of one supplier, oldest first."""
        return self._load(
            "SELECT body FROM traces WHERE supplier_id = ? ORDER BY rowid", (supplier_id,)
        )

    def all(self) -> list[DecisionTrace]:
        """Every trace, oldest first."""
        return self._load("SELECT body FROM traces ORDER BY rowid", ())

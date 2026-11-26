"""Stage 10: a pre-filled suggestion from the last similar decisions (plain SQL, no embeddings)."""

from poagent.config import Config
from poagent.models import ExceptionType, Route, Suggestion
from poagent.traces import ROUTE, TraceStore


def suggest(
    store: TraceStore,
    supplier_id: str,
    exceptions: list[ExceptionType],
    default_route: Route,
    cfg: Config,
) -> Suggestion:
    """Pre-fill from the most recent of the last `history_window` similar traces of this supplier.

    With no history the default is what the rules say, and the suggestion says so.
    """
    history = store.similar(supplier_id, exceptions, cfg.suggest.history_window)
    if not history:
        return Suggestion(
            action=default_route.value,
            based_on=[],
            prefilled={ROUTE: default_route.value, "note": "no history for this supplier"},
        )
    latest = history[0]
    route = latest.final_values[ROUTE]
    agree = sum(t.final_values[ROUTE] == route for t in history)
    return Suggestion(
        action=route,
        based_on=[t.trace_id for t in history],
        prefilled={
            ROUTE: route,
            "note": f"{agree} of the last {len(history)} similar decisions agree",
        },
    )

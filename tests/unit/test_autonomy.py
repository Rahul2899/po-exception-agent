"""The autonomy policy: which action follows each route (pure, no app)."""

from pathlib import Path

import pytest

from poagent.autonomy import choose
from poagent.config import load_config
from poagent.models import Route

POLICY = load_config(Path(__file__).parents[2] / "config.yaml").autonomy  # book_min_confidence 0.90


@pytest.mark.parametrize(
    ("route", "confidence", "order", "ready", "recipient", "action", "rule"),
    [
        (Route.AUTO_ACCEPT, 0.97, True, False, False, "book", "at least 0.90"),
        (Route.AUTO_ACCEPT, 0.90, True, False, False, "book", "at least 0.90"),
        (Route.AUTO_ACCEPT, 0.89, True, False, False, "review", "0.89 is below the gate 0.90"),
        (Route.AUTO_ACCEPT, 0.99, False, False, False, "review", "no order"),
        (Route.ASK_SUPPLIER, 0.50, True, True, True, "ask_supplier", "passed its checks"),
        (Route.ASK_SUPPLIER, 0.50, True, False, True, "review", "failed a check"),
        (Route.ASK_SUPPLIER, 0.50, True, True, False, "review", "no supplier email address"),
        (Route.BUYER_REVIEW, 1.00, True, True, True, "review", "need a person"),
    ],
)
def test_each_route_has_one_action_and_a_rule(
    route: Route,
    confidence: float,
    order: bool,
    ready: bool,
    recipient: bool,
    action: str,
    rule: str,
) -> None:
    step = choose(
        route,
        confidence,
        has_order=order,
        query_ready=ready,
        has_recipient=recipient,
        policy=POLICY,
    )
    assert step.action == action and rule in step.rule

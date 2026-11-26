"""The operator simulator: plays the buyer in the learning replay, from truth, with mistakes."""

import random
from typing import Literal

from pydantic import BaseModel

from poagent.models import Route

HumanAction = Literal["accepted", "edited", "rejected"]
_RANK = {Route.AUTO_ACCEPT: 0, Route.BUYER_REVIEW: 1, Route.ASK_SUPPLIER: 2}
_SECONDS: dict[HumanAction, float] = {"accepted": 6.0, "edited": 20.0, "rejected": 30.0}


class OperatorAction(BaseModel):
    """What the simulated buyer did with one suggestion."""

    final_route: Route
    human_action: HumanAction
    seconds: float
    mistaken: bool  # the buyer chose a wrong route on purpose of the error rate


class OperatorSim:
    """Accepts correct suggestions, corrects wrong ones, errs with probability `error_rate`.

    Deterministic: the same seed and the same line key always give the same action.
    """

    def __init__(self, error_rate: float, seed: int) -> None:
        self.error_rate = error_rate
        self.seed = seed

    def act(
        self, key: str, suggested: Route, true_route: Route, values_ok: bool = True
    ) -> OperatorAction:
        """The buyer's answer. `values_ok` False means the extracted values needed a correction."""
        rng = random.Random(f"{self.seed}:{key}")  # noqa: S311  seeded simulation, not security
        mistaken = rng.random() < self.error_rate
        wrong = sorted((r for r in Route if r is not true_route), key=lambda r: r.value)
        final = rng.choice(wrong) if mistaken else true_route
        if final is suggested and values_ok:
            action: HumanAction = "accepted"
        elif _RANK[suggested] < _RANK[final]:
            action = "rejected"  # the suggestion was too lenient
        else:
            action = "edited"
        return OperatorAction(
            final_route=final, human_action=action, seconds=_SECONDS[action], mistaken=mistaken
        )

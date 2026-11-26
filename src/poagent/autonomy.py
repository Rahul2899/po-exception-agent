"""The autonomy policy: what the agent does on its own once the pipeline has decided. Pure.

The pipeline's route stays the decision; this only chooses the action that follows it, and says
which rule allowed it, so every automatic action can be logged and undone.

| Route         | Condition                                          | Action        |
| ------------- | -------------------------------------------------- | ------------- |
| auto-accept   | order found and confidence >= book_min_confidence  | book to ERP   |
| auto-accept   | otherwise                                          | wait (person) |
| ask supplier  | a checked query and a supplier address             | send query    |
| ask supplier  | otherwise                                          | wait (person) |
| buyer review  | always                                             | wait (person) |
"""

from typing import Literal

from pydantic import BaseModel

from poagent.config import Autonomy
from poagent.models import Route

Action = Literal["book", "ask_supplier", "review"]


class AgentStep(BaseModel):
    action: Action
    rule: str  # plain words: why this action was allowed (or why a person must look)


def choose(
    route: Route,
    confidence: float,
    *,
    has_order: bool,
    query_ready: bool,
    has_recipient: bool,
    policy: Autonomy,
) -> AgentStep:
    """The action after the pipeline's route, with the rule that allows it."""
    gate = policy.book_min_confidence
    if route is Route.AUTO_ACCEPT:
        if not has_order:
            return AgentStep(action="review", rule="no order to book against")
        if confidence < gate:
            return AgentStep(
                action="review", rule=f"confidence {confidence:.2f} is below the gate {gate:.2f}"
            )
        return AgentStep(
            action="book", rule=f"every item within tolerance, confidence at least {gate:.2f}"
        )
    if route is Route.ASK_SUPPLIER:
        if not query_ready:
            return AgentStep(action="review", rule="the query to the supplier failed a check")
        if not has_recipient:
            return AgentStep(action="review", rule="no supplier email address in the message")
        return AgentStep(action="ask_supplier", rule="the query passed its checks")
    return AgentStep(action="review", rule="the checks need a person")

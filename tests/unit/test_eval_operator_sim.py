"""The operator simulator: right answers, configured mistakes, same seed same answers."""

import pytest

from poagent.eval.operator_sim import OperatorSim
from poagent.models import Route

AUTO, REVIEW, ASK = Route.AUTO_ACCEPT, Route.BUYER_REVIEW, Route.ASK_SUPPLIER


@pytest.mark.parametrize(
    ("suggested", "true", "values_ok", "action"),
    [
        (AUTO, AUTO, True, "accepted"),
        (REVIEW, REVIEW, True, "accepted"),
        (AUTO, REVIEW, True, "rejected"),  # the suggestion was too lenient
        (AUTO, ASK, True, "rejected"),
        (ASK, REVIEW, True, "edited"),  # the suggestion was stricter than needed
        (AUTO, AUTO, False, "edited"),  # right route, but the values needed a correction
    ],
)
def test_a_perfect_operator_answers_from_truth(
    suggested: Route, true: Route, values_ok: bool, action: str
) -> None:
    result = OperatorSim(0.0, seed=1).act("k", suggested, true, values_ok)
    assert (result.final_route, result.human_action, result.mistaken) == (true, action, False)


def test_accepting_is_faster_than_correcting() -> None:
    sim = OperatorSim(0.0, seed=1)
    accepted = sim.act("a", AUTO, AUTO)
    edited = sim.act("b", ASK, AUTO)
    assert accepted.seconds < edited.seconds


def test_an_operator_who_always_errs_never_gives_the_true_route() -> None:
    sim = OperatorSim(1.0, seed=3)
    answers = [sim.act(f"k{i}", AUTO, REVIEW) for i in range(50)]
    assert all(a.mistaken and a.final_route is not REVIEW for a in answers)
    assert {a.final_route for a in answers} == {AUTO, ASK}  # both wrong routes get picked


def test_the_share_of_mistakes_follows_the_error_rate() -> None:
    sim = OperatorSim(0.02, seed=7)
    wrong = sum(sim.act(f"line{i}", AUTO, AUTO).mistaken for i in range(5000))
    assert 70 <= wrong <= 130  # 100 expected; the spread of a binomial is about 10


def test_same_seed_and_key_give_the_same_answer() -> None:
    first = [OperatorSim(0.3, seed=5).act(f"k{i}", AUTO, REVIEW) for i in range(40)]
    again = [OperatorSim(0.3, seed=5).act(f"k{i}", AUTO, REVIEW) for i in range(40)]
    other = [OperatorSim(0.3, seed=6).act(f"k{i}", AUTO, REVIEW) for i in range(40)]
    assert first == again
    assert first != other

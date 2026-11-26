"""Model comparison: no key, no numbers; with a (mocked) client, one measured row per model."""

from pathlib import Path

import pytest
from _eval_fixtures import CFG
from _eval_tree import CLEAN, WRONG, add_case, fake_run, make_tree

from poagent.eval.compare import compare_models, missing_passes, pass_agreement, untimed
from poagent.llm import LLMError, LLMReply
from poagent.models import CaseRun, StageTrace


class CannedClient:
    """Returns the same reply for every call and remembers which models were asked."""

    def __init__(self, cost: float = 0.02) -> None:
        self.cost, self.models = cost, []  # type: list[float], list[str]

    def complete(self, model: str, system: str, user: str, **_: object) -> LLMReply:
        self.models.append(model)
        return LLMReply(text="{}", cost_usd=self.cost, ms=5.0, cached=False)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    data = make_tree(tmp_path)
    add_case(data, "dev", "c1", CLEAN, "S01")
    add_case(data, "dev", "c2", WRONG, "S02")
    return data


def test_without_a_key_every_row_is_not_run_and_no_number_is_made_up(root: Path) -> None:
    rows = compare_models("dev", ["a/x", "b/y"], CFG, None, root, fake_run).rows
    assert [(r.model, r.status, r.reason) for r in rows] == [
        ("a/x (single pass)", "not_run", "no API key"),
        ("b/y (single pass)", "not_run", "no API key"),
    ]
    assert all(r.field_accuracy is None and r.unsafe_auto_accept is None for r in rows)
    assert all(r.cost_usd_per_doc is None and r.p50_ms is None for r in rows)


def test_choosing_a_model_on_the_test_split_is_refused(root: Path) -> None:
    with pytest.raises(ValueError, match="tuning on test"):
        compare_models("test", ["a/x"], CFG, None, root, fake_run)


def test_a_mocked_client_gives_one_measured_row_per_model(root: Path) -> None:
    client = CannedClient(cost=0.02)

    def pipeline_for(model: str):
        def run(case: Path) -> CaseRun:
            reply = client.complete(model, "system", case.name)
            return fake_run(case, ms=40.0, cost=reply.cost_usd)

        return run

    rows = compare_models("dev", ["a/x", "b/y"], CFG, client, root, pipeline_for).rows
    assert client.models == ["a/x", "a/x", "b/y", "b/y"]  # each model ran the whole split
    for row in rows:
        assert row.status == "measured" and row.reason.startswith("scored on 2 of 2 documents")
        assert row.cost_usd_per_doc == pytest.approx(0.02)
        assert row.p50_ms == 40.0
        assert row.field_accuracy is not None and row.field_accuracy.n == 5 + 5
        assert row.unsafe_auto_accept is not None and (
            row.unsafe_auto_accept.k,
            row.unsafe_auto_accept.n,
        ) == (1, 2)


def test_a_model_that_cannot_run_is_reported_not_faked(root: Path) -> None:
    def pipeline_for(model: str):
        def run(case: Path) -> CaseRun:
            if model == "bad/model":
                raise LLMError("model rejected the request")
            return fake_run(case)

        return run

    good, bad = compare_models(
        "dev", ["ok/model", "bad/model"], CFG, CannedClient(), root, pipeline_for
    ).rows
    assert good.status == "measured"
    assert (bad.status, bad.reason, bad.field_accuracy) == (
        "not_run",
        "model rejected the request",
        None,
    )


def _with_extract_stage(run: CaseRun, status: str, passes: int | None) -> CaseRun:
    detail = {} if passes is None else {"passes": passes}
    stage = StageTrace(name="extract", status=status, summary="x", ms=1.0, detail=detail)  # type: ignore[arg-type]
    return run.model_copy(update={"stages": [stage, *run.stages]})


@pytest.mark.parametrize(
    ("status", "passes", "expected"),
    [
        ("ok", 2, False),
        ("ok", 1, True),
        ("fail", None, True),
        ("skipped", None, False),
        ("ok", None, False),  # an extractor that does not report passes (the rule baseline)
    ],
)
def test_a_document_is_incomplete_when_a_model_pass_is_missing(
    root: Path, status: str, passes: int | None, expected: bool
) -> None:
    run = _with_extract_stage(fake_run(root / "cases" / "dev" / "c1"), status, passes)
    assert missing_passes(run, 2) is expected
    assert missing_passes(fake_run(root / "cases" / "dev" / "c1"), 2) is False  # no extract stage


def test_documents_without_a_complete_reply_are_left_out_and_counted(root: Path) -> None:
    def pipeline_for(spec: str):
        def run(case: Path) -> CaseRun:
            made = fake_run(case)
            return _with_extract_stage(made, "ok", 1 if case.name == "c2" else 2)

        return run

    (row,) = compare_models("dev", ["a/x+b/y"], CFG, CannedClient(), root, pipeline_for).rows
    assert row.model == "a/x + b/y (two-pass)" and row.status == "measured"
    assert row.reason.startswith("scored on 1 of 2 documents with a complete reply")
    assert "pass agreement" not in row.reason  # no line was compared
    assert row.unsafe_auto_accept is not None and row.unsafe_auto_accept.n == 1  # only c1 counted


def test_a_model_with_no_complete_document_is_not_run(root: Path) -> None:
    def pipeline_for(spec: str):
        return lambda case: _with_extract_stage(fake_run(case), "fail", None)

    (row,) = compare_models("dev", ["a/x"], CFG, CannedClient(), root, pipeline_for).rows
    assert (row.status, row.reason) == ("not_run", "no document has a complete reply")
    assert row.field_accuracy is None


def _staged(run: CaseRun, **detail: object) -> CaseRun:
    """A run with an extract stage (two passes) and a verify stage carrying `detail`."""
    extract = {k: v for k, v in detail.items() if k != "pass_agreement"}
    stages = [
        StageTrace(
            name="extract", status="ok", summary="x", ms=1.0, detail={"passes": 2, **extract}
        ),
        StageTrace(
            name="verify",
            status="ok",
            summary="x",
            ms=1.0,
            detail={"pass_agreement": detail.get("pass_agreement")},
        ),
    ]
    return run.model_copy(update={"stages": [*stages, *run.stages]})


def test_untimed_counts_model_documents_without_recorded_model_time(root: Path) -> None:
    case = root / "cases" / "dev" / "c1"
    runs = [_staged(fake_run(case), model_ms=900.0), _staged(fake_run(case)), fake_run(case)]
    assert untimed(runs) == 1  # the run with no extract stage is not a model document


def test_pass_agreement_counts_lines_where_every_key_field_agrees(root: Path) -> None:
    case = root / "cases" / "dev" / "c1"
    runs = [
        _staged(fake_run(case), pass_agreement=[1.0, 0.6]),
        _staged(fake_run(case), pass_agreement=None),  # one pass: nothing to compare
        fake_run(case),
    ]
    agree = pass_agreement(runs, CFG.eval.wilson_z)
    assert (agree.k, agree.n) == (1, 2)
    assert pass_agreement([], CFG.eval.wilson_z).n == 0


@pytest.mark.parametrize(("model_ms", "latency"), [(120.0, 42.0), (None, None)])
def test_a_two_pass_row_reports_agreement_and_only_claims_a_recorded_latency(
    root: Path, model_ms: float | None, latency: float | None
) -> None:
    extra = {} if model_ms is None else {"model_ms": model_ms}

    def pipeline_for(spec: str):
        return lambda case: _staged(fake_run(case, ms=40.0), pass_agreement=[1.0], **extra)

    (row,) = compare_models("dev", ["a/x+b/y"], CFG, CannedClient(), root, pipeline_for).rows
    assert row.p50_ms == latency
    assert "pass agreement 2 of 2 lines" in row.reason
    assert ("no latency" in row.reason) is (model_ms is None)


def test_every_row_is_scored_on_the_documents_all_models_share(root: Path) -> None:
    def pipeline_for(spec: str):
        def run(case: Path) -> CaseRun:  # the second model never answered for c2
            lost = spec == "b/y" and case.name == "c2"
            return _with_extract_stage(fake_run(case), "ok", 0 if lost else 1)

        return run

    compared = compare_models("dev", ["a/x", "b/y"], CFG, CannedClient(), root, pipeline_for)
    assert [c.name for c in compared.cases] == ["c1"]
    assert all(r.field_accuracy is not None and r.field_accuracy.n == 5 for r in compared.rows)
    assert all("scored on 1 of 2 documents" in r.reason for r in compared.rows)

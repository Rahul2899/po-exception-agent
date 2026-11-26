"""The `poagent` command line. Thin: every command calls a function that lives elsewhere."""

import importlib
import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import structlog
import typer

from poagent.config import Config, load_config
from poagent.eval.compare import missing_passes
from poagent.models import CaseRun

app = typer.Typer(help="PO confirmation exception agent", no_args_is_help=True)
Split = Annotated[str, typer.Option("--split", help="golden, demo, dev or test")]
_NOT_BUILT = "{what} is not available yet ({error}). It is built by another lane; try again later."


@app.callback()
def main() -> None:
    """Send logs to stderr so command output stays clean."""
    level = getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO)
    structlog.configure(
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=lambda *_: structlog.PrintLogger(sys.stderr),  # stderr looked up per call
    )


def _lane(module: str, name: str) -> Callable[..., Any]:
    """Import a function from a module that another lane builds; a clear message if missing."""
    try:
        return getattr(importlib.import_module(module), name)  # type: ignore[no-any-return]
    except (ImportError, AttributeError) as error:
        typer.echo(_NOT_BUILT.format(what=f"{module}.{name}", error=error), err=True)
        raise typer.Exit(2) from error


def _guarded(module: str, name: str, *args: Any) -> None:
    """Run a lane command; a refused repeat test run prints the guard's message, not a traceback."""
    from poagent.eval.run import GuardRefusedError

    try:
        _lane(module, name)(*args)
    except GuardRefusedError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error


def _context(cfg: Config, supplier_mode: str, **kwargs: Any) -> Any:
    """A run context; 'auto' puts every supplier in mode auto, like the static evaluation."""
    from poagent.pipeline import build_context

    profiles = None
    if supplier_mode == "auto":
        from poagent.eval.run import static_profiles
        from poagent.synth.master import load_master

        profiles = static_profiles(load_master(cfg.data.root), cfg)
    return build_context(cfg, profiles=profiles, **kwargs)


def _print_run(run: CaseRun) -> None:
    typer.echo(f"case {run.case_id}  extractor {run.extractor}  PO {run.decision.po_number}")
    for stage in run.stages:
        typer.echo(f"  {stage.name:<10} {stage.status:<8} {stage.ms:7.1f} ms  {stage.summary}")
    for d in run.decision.line_decisions:
        found = ", ".join(x.value for x in d.exceptions) or "-"
        typer.echo(
            f"  line {d.po_line_no}: {d.route.value} (confidence {d.confidence:.2f}) [{found}]"
        )
        typer.echo("".join(f"      - {reason}\n" for reason in d.reasons).rstrip())
    typer.echo(
        f"DOCUMENT ROUTE: {run.decision.route.value} (confidence {run.decision.confidence:.2f})"
    )
    if run.decision.supplier_email_draft:
        typer.echo(f"\n--- supplier email draft ---\n{run.decision.supplier_email_draft}")


@app.command("run-case")
def run_case(
    case_dir: Path,
    supplier_mode: Annotated[
        str, typer.Option(help="review (a new supplier) or auto (the static evaluation)")
    ] = "review",
) -> None:
    """Run one case folder through every stage and print the stages and the decision."""
    from poagent.llm import LLMError
    from poagent.pipeline import run_case_dir

    if not (case_dir / "email.txt").is_file():
        typer.echo(f"Not a case folder (no email.txt in {case_dir}).", err=True)
        raise typer.Exit(2)
    cfg = load_config()
    try:
        _print_run(run_case_dir(case_dir, _context(cfg, supplier_mode), Path(cfg.data.root)))
    except LLMError as error:
        typer.echo(f"Stopped: {error}", err=True)
        raise typer.Exit(1) from error


@app.command()
def synth() -> None:
    """Generate the dev, test and demo cases (fixed seeds)."""
    cfg = load_config()
    _lane("poagent.synth.generate", "generate_all")(Path(cfg.data.root), cfg)


@app.command("eval")
def eval_(
    split: Split,
    final: Annotated[bool, typer.Option(help="allow a repeat test run")] = False,
    mode: Annotated[
        str | None, typer.Option(help="cached: model replies from data/recorded -> reports/model/")
    ] = None,
) -> None:
    """Evaluate a split against its ground truth and write the report."""
    _guarded("poagent.eval.commands", "cmd_eval", split, final, mode)


@app.command()
def replay(
    split: Split, final: Annotated[bool, typer.Option(help="allow a repeat test run")] = False
) -> None:
    """Learning replay on a split."""
    _guarded("poagent.eval.commands", "cmd_replay", split, final)


@app.command()
def health(split: Split) -> None:
    """Monitoring metrics and alerts for a split."""
    _lane("poagent.eval.commands", "cmd_health")(split)


@app.command()
def calibrate(
    mode: Annotated[str | None, typer.Option(help="cached: calibrate the model extractor")] = None,
) -> None:
    """Fit the confidence calibration on the dev split."""
    _lane("poagent.eval.commands", "cmd_calibrate")(mode)


@app.command("compare-models")
def compare_models(
    split: Split,
    models: Annotated[str, typer.Option(help='a,b,c+d: "c+d" is two models in two passes')],
    mode: Annotated[str, typer.Option(help="cached (recorded replies) or live")] = "cached",
) -> None:
    """Run the same split with several models next to the rule baseline."""
    _lane("poagent.eval.commands", "cmd_compare")(
        split, [m.strip() for m in models.split(",") if m.strip()], mode
    )


@app.command("stress")
def stress_(
    split: Annotated[str, typer.Option("--split", help="dev only")] = "dev",
) -> None:
    """Inject extraction faults and measure what each safeguard buys (dev split only)."""
    _lane("poagent.eval.stress_commands", "cmd_stress")(split)


@app.command()
def record(
    split: Split,
    final: Annotated[bool, typer.Option(help="required for the test split")] = False,
    stop_after: Annotated[
        int, typer.Option(help="stop after this many documents in a row with a failed pass")
    ] = 3,
    reverse: Annotated[
        bool, typer.Option(help="last case first: a second process can help")
    ] = False,
) -> None:
    """Run the model extractor on a split and save every reply under data/recorded (needs a key).

    A free model that hits its daily limit fails every call: the run stops instead of walking
    through the rest of the split. Replies already recorded are kept; run it again to resume.
    """
    from poagent.eval.run import case_dirs
    from poagent.extract import LLMExtractor
    from poagent.llm import LLMError, OpenRouterClient
    from poagent.pipeline import build_context, run_case_dir

    if split == "test" and not final:
        typer.echo("The test split is run once, at the end: pass --final.", err=True)
        raise typer.Exit(2)
    cfg = load_config()
    client = OpenRouterClient(cfg, record_dir=Path(cfg.extractor.record_dir))
    ctx = build_context(cfg, mode="live").model_copy(
        update={"client": client, "extractor": LLMExtractor(cfg, client)}
    )
    failed_in_a_row = 0
    try:
        client.api_key()  # fail before the first case, not once per case
        cases = case_dirs(split, Path(cfg.data.root))
        for case in cases[::-1] if reverse else cases:
            run = run_case_dir(case, ctx, Path(cfg.data.root))
            typer.echo(f"{case.name}: {run.decision.route.value} (cost {run.cost_usd:.5f} USD)")
            failed_in_a_row = failed_in_a_row + 1 if missing_passes(run, 2) else 0
            if failed_in_a_row >= stop_after:
                typer.echo(f"Stopped: {failed_in_a_row} documents in a row lost a pass.", err=True)
                raise typer.Exit(1)
    except LLMError as error:
        typer.echo(f"Stopped: {error}", err=True)
        raise typer.Exit(1) from error


@app.command()
def export(
    out: Annotated[Path, typer.Option(help="folder the web app reads")] = Path("web/public/demo"),
) -> None:
    """Write the demo bundle (cases, evaluation, replay, health) for the web app.
    This is evaluation tooling: cases run in the static context of the evaluation (every
    supplier in mode auto, as `run-case --supplier-mode auto`), not as a new supplier would be.

    The demo shows the system after the dev replay: the supplier quirks it learned there (date
    order, the weekday meant by KW) are applied when reports/replay_dev.json exists.
    """
    cfg = load_config()
    ctx = _context(cfg, "auto")
    replay = Path("reports/replay_dev.json")
    if replay.is_file():
        from poagent.results import ReplayResult

        learned = ReplayResult.model_validate_json(replay.read_text()).learned_profiles
        ctx = ctx.model_copy(
            update={
                "profiles": {
                    sid: p.model_copy(
                        update={
                            "date_locale": learned[sid].date_locale,
                            "kw_weekday": learned[sid].kw_weekday,
                        }
                    )
                    if sid in learned
                    else p
                    for sid, p in ctx.profiles.items()
                }
            }
        )
    _lane("poagent.eval.export", "export_bundle")(out, ctx, cfg, Path(cfg.data.root))


@app.command()
def serve(
    port: int = 8000,
    feed: Annotated[
        bool, typer.Option(help="Drop a supplier email into the mailbox now and then")
    ] = False,
) -> None:
    """Start the Plumbline agent and API on 127.0.0.1 (local only); a fresh store is seeded."""
    import uvicorn

    from poagent.api.main import FEED_ENV

    os.environ[FEED_ENV] = "1" if feed else "0"
    uvicorn.run("poagent.api.main:factory", factory=True, host="127.0.0.1", port=port)

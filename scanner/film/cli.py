from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path

import click

from scanner.analysis.claude_cli import (
    ClaudeCliTextPlanner,
    check_claude_cli,
    validate_claude_model,
)
from scanner.config import (
    CLAUDE_PREFLIGHT_TIMEOUT_S,
    DEFAULT_CLAUDE_MODEL,
    FILM_DEFAULT_MAX_PARTS,
    FILM_DEFAULT_TARGET_SECONDS,
    FILM_MAX_PARTS_LIMIT,
)
from scanner.errors import (
    ClaudeCliSetupError,
    PlanFileError,
    PlanningError,
    RenderError,
    UsageLimitReached,
    VisionBackendError,
)
from scanner.film.library import load_library
from scanner.film.models import EditPlan, FilmRequest
from scanner.film.plan_io import read_plan, write_plan
from scanner.film.planner import plan_film
from scanner.film.render import missing_encoders, render_film
from scanner.film.validation import check_plan_for_build
from scanner.output.sidecar import read_sidecar
from scanner.utils.logging import setup_logging
from scanner.video.probe import probe_render_info

logger = logging.getLogger(__name__)

_EXIT_FAILURE = 1
_EXIT_USAGE_LIMIT = 2


def _fail(message: str, code: int = _EXIT_FAILURE) -> None:
    click.echo(f"ERROR: {message}", err=True)
    sys.exit(code)


def _plan_path_for(output: Path) -> Path:
    return output.with_name(f"{output.stem}.plan.json")


@click.command()
@click.option(
    "--folder",
    required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Folder with analyzed videos (those with description sidecars).",
)
@click.option(
    "--output",
    required=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Film to write (.mp4). The plan is saved next to it as <name>.plan.json.",
)
@click.option("--scenario", default=None, help="Scenario text for the film.")
@click.option(
    "--scenario-file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Read the scenario from a UTF-8 text file.",
)
@click.option(
    "--target-seconds",
    type=click.FloatRange(min=0, min_open=True),
    default=FILM_DEFAULT_TARGET_SECONDS,
    show_default=True,
    help="Wanted film length in seconds (greater than 0).",
)
@click.option(
    "--max-parts",
    type=click.IntRange(min=1, max=FILM_MAX_PARTS_LIMIT),
    default=FILM_DEFAULT_MAX_PARTS,
    show_default=True,
    help=f"Maximum number of parts, 1 to {FILM_MAX_PARTS_LIMIT}.",
)
@click.option(
    "--plan",
    "plan_file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Build the film from this saved plan; no planning request is made.",
)
@click.option(
    "--plan-only",
    is_flag=True,
    default=False,
    help="Write the plan file and stop; no film.",
)
@click.option(
    "--recursive", is_flag=True, default=False, help="Look in sub-folders too."
)
@click.option(
    "--force", is_flag=True, default=False, help="Overwrite existing output files."
)
@click.option(
    "--model",
    default=DEFAULT_CLAUDE_MODEL,
    show_default=True,
    help="Claude model alias used for planning.",
)
@click.option(
    "--verbose", is_flag=True, default=False, help="Enable DEBUG-level logging."
)
def main(
    folder: Path,
    output: Path,
    scenario: str | None,
    scenario_file: Path | None,
    target_seconds: float,
    max_parts: int,
    plan_file: Path | None,
    plan_only: bool,
    recursive: bool,
    force: bool,
    model: str,
    verbose: bool,
) -> None:
    """Plan and render a film from analyzed videos, following a scenario."""
    setup_logging(verbose=verbose)

    if plan_file is not None:
        if plan_only or scenario is not None or scenario_file is not None:
            raise click.UsageError(
                "--plan cannot be combined with --plan-only, --scenario or --scenario-file."
            )
        scenario_text = ""
    else:
        if (scenario is None) == (scenario_file is None):
            raise click.UsageError("Give exactly one of --scenario or --scenario-file.")
        scenario_text = (
            scenario if scenario is not None else _read_scenario(scenario_file)
        )
    if not validate_claude_model(model):
        _fail(f"invalid --model value: {model!r}")
    if output.suffix.lower() != ".mp4":
        _fail(f"--output must end in .mp4: {output}")

    try:
        request = FilmRequest(
            folder=folder,
            output=output.resolve(),
            scenario=scenario_text,
            target_seconds=target_seconds,
            max_parts=max_parts,
            recursive=recursive,
            force=force,
            plan_only=plan_only,
            plan_path=plan_file.resolve() if plan_file is not None else None,
        )
    except ValueError as exc:
        _fail(str(exc))
        return

    plan_path = request.plan_path or _plan_path_for(request.output)
    _refuse_existing_files(request, plan_path)
    if not request.output.parent.is_dir():
        _fail(f"Output folder does not exist: {request.output.parent}")
    if not plan_only and (
        shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None
    ):
        _fail("ffmpeg not found. Install ffmpeg and make sure it is on PATH.")
    if not plan_only:
        lacking = missing_encoders()
        if lacking:
            _fail(
                f"ffmpeg lacks the {', '.join(lacking)} encoder. Install a full ffmpeg build."
            )

    if request.plan_path is not None:
        _build_from_plan(request)
        return
    _plan_and_build(request, plan_path, model)


def _refuse_existing_files(request: FilmRequest, plan_path: Path) -> None:
    """Never overwrite the film, or a plan file this run would write, without --force."""
    candidates = []
    if not request.plan_only:
        candidates.append(request.output)
    if request.plan_path is None:
        candidates.append(plan_path)
    for existing in candidates:
        if existing.exists() and not request.force:
            _fail(f"{existing} already exists. Use --force to overwrite.")


def _plan_and_build(request: FilmRequest, plan_path: Path, model: str) -> None:
    library, skipped = load_library(request.folder, request.recursive)
    if not library:
        _fail(
            f"No analyzed videos found in {request.folder}. "
            f"Run 'scan --folder {request.folder}' first."
        )
    if skipped:
        click.echo(
            f"WARNING: {skipped} video(s) skipped (no description sidecar).", err=True
        )

    try:
        check_claude_cli(timeout=CLAUDE_PREFLIGHT_TIMEOUT_S)
    except ClaudeCliSetupError as exc:
        _fail(str(exc))

    try:
        outcome = plan_film(request, library, ClaudeCliTextPlanner(model=model))
    except UsageLimitReached:
        _fail(
            "Claude usage limit reached while planning. No plan or film was written; "
            "try again after the limit resets.",
            _EXIT_USAGE_LIMIT,
        )
        return
    except (PlanningError, VisionBackendError) as exc:
        _fail(str(exc))
        return
    for warning in outcome.warnings:
        click.echo(f"WARNING: {warning}", err=True)

    write_plan(outcome.plan, plan_path)
    click.echo(f"Plan saved: {plan_path.name}")
    if request.plan_only:
        click.echo(f"Parts: {len(outcome.plan.parts)}")
        return

    length = _render(outcome.plan, request)
    _print_summary(outcome.plan, request, length, len(library), skipped)


def _build_from_plan(request: FilmRequest) -> None:
    assert request.plan_path is not None
    try:
        plan = read_plan(request.plan_path, FILM_DEFAULT_MAX_PARTS)
        check_plan_for_build(plan, probe_render_info, _sidecar_duration)
    except PlanFileError as exc:
        _fail(str(exc))
        return
    length = _render(plan, request)
    _print_summary(plan, request, length, None, None)


def _sidecar_duration(video: Path) -> float | None:
    analysis = read_sidecar(video)
    return analysis.duration_seconds if analysis is not None else None


def _render(plan: EditPlan, request: FilmRequest) -> float:
    try:
        return render_film(plan, request.output)
    except RenderError as exc:
        _fail(str(exc))
        return 0.0


def _read_scenario(path: Path | None) -> str:
    assert path is not None
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _fail(f"Cannot read scenario file {path}: {exc}")
        return ""


def _print_summary(
    plan: EditPlan,
    request: FilmRequest,
    length: float,
    library_size: int | None,
    skipped: int | None,
) -> None:
    used = len({part.source for part in plan.parts})
    target = (
        plan.target_seconds if request.plan_path is not None else request.target_seconds
    )
    summary = f"Parts: {len(plan.parts)} | Length: {length:.1f}s"
    if target > 0:
        summary += f" (target {target:.1f}s)"
    summary += f" | Videos used: {used}"
    if library_size is not None:
        summary += f" of {library_size}"
    if skipped is not None:
        summary += f" | Skipped (no description): {skipped}"
    click.echo(f"Film written: {request.output}")
    click.echo(summary)


if __name__ == "__main__":
    main()

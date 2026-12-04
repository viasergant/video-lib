from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path

import click

from scanner.config import CLIP_LIST_NAME
from scanner.errors import PlanFileError
from scanner.film.clips import (
    Clip,
    ClipExportError,
    ClipsExistError,
    export_clips,
)
from scanner.film.plan_io import read_plan
from scanner.film.render import missing_encoders
from scanner.utils.logging import setup_logging

logger = logging.getLogger(__name__)

_EXIT_FAILURE = 1
_EXIT_INTERRUPTED = 130
_NAMES_SHOWN = 5
_NAMES_SHOWN = 5


def _fail(message: str) -> None:
    click.echo(f"ERROR: {message}", err=True)
    sys.exit(_EXIT_FAILURE)


def _related(first: Path, second: Path) -> bool:
    """True when the folders are the same or one contains the other."""
    return (
        first == second or first.is_relative_to(second) or second.is_relative_to(first)
    )


@click.command()
@click.option(
    "--plan",
    "plan_file",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Plan file (<name>.plan.json) to export.",
)
@click.option(
    "--output-dir",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Folder for the clips and the clip list; created when missing.",
)
@click.option(
    "--folder",
    default=None,
    type=click.Path(file_okay=False, path_type=Path),
    help="The source video folder; clips are never written into it.",
)
@click.option(
    "--force",
    is_flag=True,
    default=False,
    help="Replace clip files and the clip list that already exist.",
)
@click.option(
    "--verbose", is_flag=True, default=False, help="Enable DEBUG-level logging."
)
def main(
    plan_file: Path,
    output_dir: Path,
    folder: Path | None,
    force: bool,
    verbose: bool,
) -> None:
    """Cut every part of a film plan into its own clip, for use in a video editor."""
    setup_logging(verbose=verbose)
    target = output_dir.resolve()
    if folder is not None and _related(target, folder.resolve()):
        _fail(f"--output-dir must not be the video folder or inside it: {output_dir}")
    try:
        plan = read_plan(plan_file)
    except PlanFileError as exc:
        _fail(str(exc))
        return
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        _fail("ffmpeg not found. Install ffmpeg and make sure it is on PATH.")
    lacking = missing_encoders()
    if lacking:
        _fail(
            f"ffmpeg lacks the {', '.join(lacking)} encoder. Install a full ffmpeg build."
        )

    def started(clip: Clip, total: int) -> None:
        click.echo(f"Clip {clip.number}/{total}: {clip.name}")

    def written(clip: Clip) -> None:
        click.echo(f"Written: {clip.name}")

    def failed(clip: Clip) -> None:
        click.echo(
            f"ERROR: Clip {clip.number} ({clip.source.name}): {clip.error}", err=True
        )

    try:
        outcome = export_clips(
            plan,
            target,
            force=force,
            on_start=started,
            on_written=written,
            on_failure=failed,
        )
    except ClipsExistError as exc:
        shown = ", ".join(exc.names[:_NAMES_SHOWN])
        more = len(exc.names) - _NAMES_SHOWN
        suffix = f" and {more} more" if more > 0 else ""
        _fail(
            f"These files already exist: {shown}{suffix}. Use --force to replace them."
        )
        return
    except ClipExportError as exc:
        _fail(str(exc))
        return
    except KeyboardInterrupt:
        click.echo("Interrupted.", err=True)
        sys.exit(_EXIT_INTERRUPTED)

    click.echo(
        f"Clips: {len(outcome.written)} of {len(outcome.clips)} | "
        f"Length: {outcome.total_seconds:.1f}s | Folder: {target}"
    )
    if (target / CLIP_LIST_NAME).is_file():
        click.echo(f"List: {target / CLIP_LIST_NAME}")
    if outcome.failed:
        sys.exit(_EXIT_FAILURE)


if __name__ == "__main__":
    main()

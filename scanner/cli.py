from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import click

from scanner.analysis.claude_cli import (
    ClaudeCliAnalyzer,
    check_claude_cli,
    validate_claude_model,
)
from scanner.analysis.vision import GeminiAnalyzer, LLaVAAnalyzer, VisionAnalyzer
from scanner.config import (
    CLAUDE_FRAMES_PER_REQUEST,
    CLAUDE_MAX_FRAMES_PER_VIDEO,
    CLAUDE_PREFLIGHT_TIMEOUT_S,
    DEFAULT_CLAUDE_MODEL,
    DEFAULT_GOOGLE_MODEL,
    DEFAULT_OLLAMA_HOST,
    DEFAULT_OLLAMA_MODEL,
    SUPPORTED_EXTENSIONS,
    WHISPER_COMPUTE_TYPE,
    WHISPER_DEVICE,
    WHISPER_MODEL,
)
from scanner.errors import ClaudeCliSetupError, UsageLimitReached
from scanner.output.sidecar import sidecar_exists
from scanner.pipeline import VideoProcessor
from scanner.utils.logging import setup_logging

if TYPE_CHECKING:
    from faster_whisper import WhisperModel

logger = logging.getLogger(__name__)


def _validate_only(only: tuple[Path, ...], folder: Path) -> list[Path]:
    """Resolve ``--only`` values: each must be a supported video inside *folder*."""
    root = folder.resolve()
    chosen: list[Path] = []
    for path in only:
        resolved = path.resolve()
        inside = resolved.is_relative_to(root)
        if not (
            inside
            and resolved.is_file()
            and resolved.suffix.lower() in SUPPORTED_EXTENSIONS
        ):
            click.echo(
                f"ERROR: --only {path} is not a supported video inside {folder}",
                err=True,
            )
            sys.exit(1)
        if resolved not in chosen:
            chosen.append(resolved)
    return sorted(chosen)


@click.command()
@click.option(
    "--folder",
    required=True,
    type=click.Path(exists=True, file_okay=False, dir_okay=True, path_type=Path),
    help="Path to the folder to scan for video files.",
)
@click.option(
    "--prompt",
    default="Describe what is happening in this video.",
    show_default=True,
    help="Prompt passed to the vision model for each frame and overall description.",
)
@click.option(
    "--recursive",
    is_flag=True,
    default=False,
    help="Recurse into sub-folders when discovering video files.",
)
@click.option(
    "--vision-backend",
    "vision_backend",
    default="ollama",
    show_default=True,
    type=click.Choice(["ollama", "google", "claude-cli"], case_sensitive=False),
    help=(
        "Vision backend: 'ollama' (local), 'google' (Gemini API) or "
        "'claude-cli' (Claude subscription via the Claude CLI)."
    ),
)
@click.option(
    "--model",
    default=None,
    help=(
        "Model name for vision inference. "
        f"Defaults to '{DEFAULT_OLLAMA_MODEL}' for ollama or "
        f"'{DEFAULT_GOOGLE_MODEL}' for google or '{DEFAULT_CLAUDE_MODEL}' for claude-cli."
    ),
)
@click.option(
    "--google-api-key",
    "google_api_key",
    default=None,
    envvar="GOOGLE_API_KEY",
    help=(
        "Google Gemini API key. Required when --vision-backend=google. "
        "Can also be set via the GOOGLE_API_KEY environment variable."
    ),
)
@click.option(
    "--claude-batch-size",
    "claude_batch_size",
    default=CLAUDE_FRAMES_PER_REQUEST,
    show_default=True,
    type=click.IntRange(min=1),
    help="claude-cli backend: frames described per request.",
)
@click.option(
    "--claude-max-frames",
    "claude_max_frames",
    default=CLAUDE_MAX_FRAMES_PER_VIDEO,
    show_default=True,
    type=click.IntRange(min=1),
    help="claude-cli backend: maximum frames sent to Claude per video.",
)
@click.option(
    "--only",
    "only",
    multiple=True,
    type=click.Path(path_type=Path),
    help="Process only this video (repeatable); it must be a supported video inside --folder.",
)
@click.option(
    "--whisper-model",
    "whisper_model_name",
    default=WHISPER_MODEL,
    show_default=True,
    help="faster-whisper model size (e.g. tiny, base, small, medium, large).",
)
@click.option(
    "--workers",
    default=1,
    show_default=True,
    type=int,
    help="Number of parallel video-processing workers.",
)
@click.option(
    "--verbose",
    is_flag=True,
    default=False,
    help="Enable DEBUG-level logging.",
)
def main(
    folder: Path,
    prompt: str,
    recursive: bool,
    vision_backend: str,
    model: str | None,
    google_api_key: str | None,
    claude_batch_size: int,
    claude_max_frames: int,
    only: tuple[Path, ...],
    whisper_model_name: str,
    workers: int,
    verbose: bool,
) -> None:
    """Scan a folder for video files and generate JSON sidecar analysis files."""
    setup_logging(verbose=verbose)
    only_files = _validate_only(only, folder)

    # lazy imports so the module stays importable even when these heavy
    # optional packages are absent (e.g. during unit-test collection)
    from faster_whisper import WhisperModel as _WhisperModel

    # Step 1: build the vision analyzer based on the selected backend
    max_vision_frames: int | None = None
    if vision_backend == "google":
        if not google_api_key:
            click.echo(
                "ERROR: --google-api-key (or GOOGLE_API_KEY env var) is required "
                "when using --vision-backend=google",
                err=True,
            )
            sys.exit(1)

        import google.generativeai as _genai  # type: ignore[import-untyped]

        effective_model = model or DEFAULT_GOOGLE_MODEL
        _genai.configure(api_key=google_api_key)
        gemini_client = _genai.GenerativeModel(effective_model)
        analyzer: VisionAnalyzer = GeminiAnalyzer(
            client=gemini_client, model=effective_model
        )
        logger.debug(
            "Google Gemini backend configured with model '%s'", effective_model
        )
    elif vision_backend == "claude-cli":
        claude_alias = model or DEFAULT_CLAUDE_MODEL
        if not validate_claude_model(claude_alias):
            click.echo(
                f"ERROR: invalid --model value for claude-cli: {claude_alias!r}",
                err=True,
            )
            sys.exit(1)
        try:
            check_claude_cli(timeout=CLAUDE_PREFLIGHT_TIMEOUT_S)
        except ClaudeCliSetupError as exc:
            click.echo(f"ERROR: {exc}", err=True)
            sys.exit(1)
        effective_model = f"claude-cli:{claude_alias}"
        analyzer = ClaudeCliAnalyzer(
            model=claude_alias, frames_per_request=claude_batch_size
        )
        max_vision_frames = claude_max_frames
        logger.debug("Claude CLI backend configured with model '%s'", claude_alias)
    else:
        import ollama as _ollama  # type: ignore[import-untyped]

        effective_model = model or DEFAULT_OLLAMA_MODEL
        ollama_client = _ollama.Client(host=DEFAULT_OLLAMA_HOST)
        try:
            ollama_client.list()
        except Exception as exc:
            click.echo(
                f"ERROR: Cannot connect to Ollama at {DEFAULT_OLLAMA_HOST}: {exc}",
                err=True,
            )
            sys.exit(1)

        logger.debug("Ollama connectivity confirmed at %s", DEFAULT_OLLAMA_HOST)
        analyzer = LLaVAAnalyzer(client=ollama_client, model=effective_model)

    # Step 2: load WhisperModel once, shared across all videos
    logger.info("Loading Whisper model '%s' ...", whisper_model_name)
    whisper = _WhisperModel(
        whisper_model_name,
        device=WHISPER_DEVICE,
        compute_type=WHISPER_COMPUTE_TYPE,
    )
    logger.debug("Whisper model loaded")

    # Step 3: discover video files
    glob_fn = folder.rglob if recursive else folder.glob
    video_files: list[Path] = only_files or sorted(
        p
        for p in glob_fn("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )

    if not video_files:
        click.echo("No video files found in the specified folder.", err=True)
        sys.exit(0)

    logger.info("Found %d video file(s) in %s", len(video_files), folder)

    # Step 4: process each video; skip if sidecar already exists
    processor = VideoProcessor(
        analyzer=analyzer,
        whisper_model=whisper,
        model=effective_model,
        prompt=prompt,
        max_vision_frames=max_vision_frames,
    )

    processed = 0
    skipped = 0
    failed = 0
    stopped_by_limit = False

    for video_path in video_files:
        if sidecar_exists(video_path):
            logger.info("Skipping %s (sidecar already exists)", video_path)
            skipped += 1
            continue

        logger.info("Processing %s ...", video_path)
        try:
            processor.process(video_path)
            processed += 1
        except UsageLimitReached:
            logger.error("Usage limit reached while processing %s", video_path)
            stopped_by_limit = True
            break
        except Exception:
            logger.error("Failed to process %s", video_path, exc_info=True)
            failed += 1

    click.echo(f"Done. processed={processed}, skipped={skipped}, failed={failed}")
    if stopped_by_limit:
        click.echo(
            f"Stopped: Claude usage limit reached after {processed} completed video(s). "
            "Re-run later to resume."
        )
        sys.exit(2)
    if failed:
        sys.exit(1)

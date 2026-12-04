from __future__ import annotations

import logging
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from scanner.config import (
    CLIP_CUT_TIMEOUT_S,
    CLIP_DURATION_TOLERANCE_S,
    CLIP_LIST_NAME,
    CLIP_STEM_MAX_CHARS,
    FILM_FPS,
)
from scanner.film.models import EditPlan
from scanner.film.render import FfmpegRunner, Probe, choose_canvas, run_ffmpeg
from scanner.models import RenderInfo
from scanner.video.probe import probe_render_info

logger = logging.getLogger(__name__)

_AUDIO_RATE = 48000
_STDERR_TAIL_CHARS = 300
_UNSAFE_STEM_CHARS = re.compile(r"[^A-Za-z0-9._-]")

CLIP_WAITING = "waiting"
CLIP_CUTTING = "cutting"
CLIP_DONE = "done"
CLIP_FAILED = "failed"


class ClipExportError(Exception):
    """The export cannot start (for example the folder cannot be created)."""


class ClipsExistError(ClipExportError):
    """Files the export would write already exist and ``force`` was not given."""

    def __init__(self, names: list[str]) -> None:
        super().__init__(f"Files already exist: {', '.join(names)}")
        self.names = names


@dataclass
class Clip:
    """One part of the plan as a separate file (``data-model.md`` ``Clip.*``)."""

    number: int
    name: str
    source: Path
    start: float
    end: float
    reason: str = ""
    state: str = CLIP_WAITING
    error: str | None = None

    @property
    def length(self) -> float:
        return self.end - self.start


@dataclass
class ExportOutcome:
    clips: list[Clip]
    folder: Path

    @property
    def written(self) -> list[Clip]:
        return [clip for clip in self.clips if clip.state == CLIP_DONE]

    @property
    def failed(self) -> list[Clip]:
        return [clip for clip in self.clips if clip.state == CLIP_FAILED]

    @property
    def total_seconds(self) -> float:
        return sum(clip.length for clip in self.written)


def clip_name(number: int, total: int, source: Path) -> str:
    """``<NN>_<stem>.mp4``; numbers are zero-padded so file-name order is plan order."""
    width = max(2, len(str(total)))
    safe = _UNSAFE_STEM_CHARS.sub("_", source.stem).lstrip(".")
    stem = safe[:CLIP_STEM_MAX_CHARS] or "clip"
    return f"{number:0{width}d}_{stem}.mp4"


def plan_clips(plan: EditPlan) -> list[Clip]:
    """The clips an export of *plan* produces, in plan order."""
    total = len(plan.parts)
    return [
        Clip(
            number=index,
            name=clip_name(index, total, part.source),
            source=part.source,
            start=part.start,
            end=part.end,
            reason=part.reason,
        )
        for index, part in enumerate(plan.parts, start=1)
    ]


def existing_outputs(clips: list[Clip], folder: Path) -> list[str]:
    """Names the export would write that are already in *folder*."""
    names = [clip.name for clip in clips] + [CLIP_LIST_NAME]
    return [name for name in names if (folder / name).exists()]


def build_clip_argv(
    clip: Clip, canvas: tuple[int, int], has_audio: bool, partial: Path
) -> list[str]:
    """The ffmpeg command line that cuts one clip (accurate cut, common canvas)."""
    width, height = canvas
    length = f"{clip.length:.3f}"
    argv = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{clip.start:.3f}",
        "-t",
        length,
        "-i",
        str(clip.source),
    ]
    video_filter = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FILM_FPS},format=yuv420p"
    )
    audio_map = "0:a:0"
    if not has_audio:
        argv += ["-f", "lavfi", "-i", f"anullsrc=r={_AUDIO_RATE}:cl=stereo"]
        audio_map = "1:a:0"
    argv += [
        "-map",
        "0:v:0",
        "-map",
        audio_map,
        "-vf",
        video_filter,
        "-af",
        f"aresample={_AUDIO_RATE},aformat=sample_fmts=fltp:channel_layouts=stereo",
        "-t",
        length,
        "-c:v",
        "libx264",
        "-crf",
        "20",
        "-preset",
        "medium",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        str(partial),
    ]
    return argv


def export_clips(
    plan: EditPlan,
    folder: Path,
    *,
    force: bool = False,
    runner: FfmpegRunner = run_ffmpeg,
    probe: Probe = probe_render_info,
    timeout: float = CLIP_CUT_TIMEOUT_S,
    on_start: Callable[[Clip, int], None] | None = None,
    on_written: Callable[[Clip], None] | None = None,
    on_failure: Callable[[Clip], None] | None = None,
) -> ExportOutcome:
    """Cut every part of *plan* into its own clip inside *folder*.

    A part that cannot be cut is marked failed and the others still run. Each clip is written as
    ``<name>.partial.mp4`` and renamed after its length was checked, so no partial file
    survives a failure or an interrupt. Only the clips and the list file are ever written.

    Raises:
        ClipsExistError: files would be overwritten and *force* is false.
        ClipExportError: the folder cannot be created.
    """
    clips = plan_clips(plan)
    existing = existing_outputs(clips, folder)
    if existing and not force:
        raise ClipsExistError(existing)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ClipExportError(f"Cannot create the folder {folder}: {exc}") from exc

    infos = _probe_sources(clips, probe, on_failure)
    ready = [clip for clip in clips if clip.state != CLIP_FAILED]
    outcome = ExportOutcome(clips=clips, folder=folder)
    if not ready:
        return outcome
    sub_plan = EditPlan(
        scenario=plan.scenario,
        target_seconds=plan.target_seconds,
        max_parts=len(ready),
        title=plan.title,
        parts=[plan.parts[clip.number - 1] for clip in ready],
    )
    canvas = choose_canvas(sub_plan, infos)

    try:
        for clip in ready:
            if on_start is not None:
                on_start(clip, len(clips))
            clip.state = CLIP_CUTTING
            error = _cut(
                clip, folder, canvas, infos[clip.source], runner, probe, timeout
            )
            if error is None:
                clip.state = CLIP_DONE
                if on_written is not None:
                    on_written(clip)
            else:
                clip.state, clip.error = CLIP_FAILED, error
                logger.error("Clip %d (%s) failed", clip.number, clip.source.name)
                if on_failure is not None:
                    on_failure(clip)
    finally:
        for clip in clips:
            if clip.state == CLIP_CUTTING:
                clip.state = CLIP_WAITING
        _write_list_quietly(folder, clips)
    return outcome


def _probe_sources(
    clips: list[Clip], probe: Probe, on_failure: Callable[[Clip], None] | None
) -> dict[Path, RenderInfo]:
    infos: dict[Path, RenderInfo] = {}
    problems: dict[Path, str] = {}
    for clip in clips:
        if clip.source not in infos and clip.source not in problems:
            try:
                infos[clip.source] = probe(clip.source)
            except (RuntimeError, ValueError, OSError) as exc:
                problems[clip.source] = f"Cannot read {clip.source.name}: {exc}"
        if clip.source in problems:
            clip.state, clip.error = CLIP_FAILED, problems[clip.source]
            if on_failure is not None:
                on_failure(clip)
    return infos


def _cut(
    clip: Clip,
    folder: Path,
    canvas: tuple[int, int],
    info: RenderInfo,
    runner: FfmpegRunner,
    probe: Probe,
    timeout: float,
) -> str | None:
    """Cut one clip; return an error message, or None on success."""
    final = folder / clip.name
    partial = folder / f"{clip.name}.partial.mp4"
    argv = build_clip_argv(clip, canvas, info.has_audio, partial)
    try:
        try:
            completed = runner(argv, timeout)
        except subprocess.TimeoutExpired:
            return f"ffmpeg did not finish within {timeout:g} seconds."
        except OSError as exc:
            return f"Could not run ffmpeg: {exc}"
        if completed.returncode != 0:
            tail = (completed.stderr or "").strip()[-_STDERR_TAIL_CHARS:]
            return f"ffmpeg failed (exit {completed.returncode}): {tail}"
        try:
            actual = probe(partial).duration_seconds
        except (RuntimeError, ValueError, OSError) as exc:
            return f"The clip cannot be read: {exc}"
        if abs(actual - clip.length) > CLIP_DURATION_TOLERANCE_S:
            return f"The clip is {actual:.1f}s long, expected {clip.length:.1f}s."
        try:
            os.replace(partial, final)
        except OSError as exc:
            return f"Cannot write {final.name}: {exc}"
        return None
    finally:
        partial.unlink(missing_ok=True)


def clip_list_text(clips: list[Clip]) -> str:
    """``name | source file | start | end | length | reason`` for each written clip (``ClipList``)."""
    lines = []
    for clip in clips:
        if clip.state != CLIP_DONE:
            continue
        reason = " ".join(clip.reason.split()).replace("|", "/")
        lines.append(
            f"{clip.name} | {clip.source.name} | {clip.start:.1f}s | {clip.end:.1f}s | "
            f"{clip.length:.1f}s | {reason}"
        )
    return "\n".join(lines) + ("\n" if lines else "")


def write_clip_list(folder: Path, clips: list[Clip]) -> bool:
    """Write the list of written clips atomically; False when there is nothing to list."""
    text = clip_list_text(clips)
    if not text:
        return False
    target = folder / CLIP_LIST_NAME
    temporary = folder / f".{CLIP_LIST_NAME}.partial"
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def _write_list_quietly(folder: Path, clips: list[Clip]) -> None:
    try:
        write_clip_list(folder, clips)
    except OSError:
        logger.error("Could not write %s in %s", CLIP_LIST_NAME, folder)

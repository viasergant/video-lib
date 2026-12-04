from __future__ import annotations

import logging
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from scanner.config import (
    FILM_CANVAS_LANDSCAPE,
    FILM_CANVAS_PORTRAIT,
    FILM_DURATION_TOLERANCE_S,
    FILM_FPS,
    FILM_RENDER_TIMEOUT_S,
)
from scanner.errors import RenderError
from scanner.film.models import EditPlan
from scanner.models import RenderInfo
from scanner.video.probe import probe_render_info

logger = logging.getLogger(__name__)

FfmpegRunner = Callable[[list[str], float], "subprocess.CompletedProcess[str]"]
Probe = Callable[[Path], RenderInfo]

_AUDIO_RATE = 48000
_STDERR_TAIL_CHARS = 300


def run_ffmpeg(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    """Run ffmpeg without a shell; the child is killed if the timeout or Ctrl-C hits."""
    return subprocess.run(
        argv, capture_output=True, text=True, timeout=timeout, check=False
    )


def render_film(
    plan: EditPlan,
    output: Path,
    runner: FfmpegRunner = run_ffmpeg,
    probe: Probe = probe_render_info,
    timeout: float = FILM_RENDER_TIMEOUT_S,
) -> float:
    """Cut and join the parts of *plan* into *output* with one ffmpeg run.

    The film is written to ``<output>.partial.mp4`` and renamed into place only after its
    length was checked; the partial file never survives, whatever happens.

    Returns:
        The length of the finished film in seconds.

    Raises:
        RenderError: when a source cannot be probed, ffmpeg fails or times out, or the
            film's length differs from the plan by more than the tolerance.
    """
    infos = _probe_sources(plan, probe)
    for source, info in infos.items():
        if info.hdr:
            logger.warning(
                "%s looks like HDR; colours may look flat in the SDR film.", source.name
            )

    partial = output.with_name(output.name + ".partial.mp4")
    argv = build_argv(plan, infos, partial)
    try:
        try:
            completed = runner(argv, timeout)
        except subprocess.TimeoutExpired as exc:
            raise RenderError(
                f"ffmpeg did not finish within {timeout:g} seconds."
            ) from exc
        except OSError as exc:
            raise RenderError(f"Could not run ffmpeg: {exc}") from exc
        if completed.returncode != 0:
            tail = (completed.stderr or "").strip()[-_STDERR_TAIL_CHARS:]
            raise RenderError(f"ffmpeg failed (exit {completed.returncode}): {tail}")
        actual = _check_result(partial, plan.total_seconds, probe)
        os.replace(partial, output)
        return actual
    finally:
        partial.unlink(missing_ok=True)


def choose_canvas(plan: EditPlan, infos: dict[Path, RenderInfo]) -> tuple[int, int]:
    """1080x1920 when upright parts make up most of the film's length, else 1920x1080."""
    upright = sum(part.length for part in plan.parts if infos[part.source].is_upright)
    if upright * 2 > plan.total_seconds:
        return FILM_CANVAS_PORTRAIT
    return FILM_CANVAS_LANDSCAPE


def build_argv(
    plan: EditPlan, infos: dict[Path, RenderInfo], partial: Path
) -> list[str]:
    """The complete ffmpeg command line (contracts/render.md)."""
    width, height = choose_canvas(plan, infos)
    argv = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for part in plan.parts:
        argv += [
            "-ss",
            f"{part.start:.3f}",
            "-t",
            f"{part.length:.3f}",
            "-i",
            str(part.source),
        ]

    chains: list[str] = []
    labels: list[str] = []
    next_input = len(plan.parts)
    for index, part in enumerate(plan.parts):
        duration = f"{part.length:.3f}"
        chains.append(
            f"[{index}:v]trim=duration={duration},setpts=PTS-STARTPTS,"
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FILM_FPS},"
            f"format=yuv420p[v{index}]"
        )
        if infos[part.source].has_audio:
            audio_input = index
        else:
            argv += ["-f", "lavfi", "-i", f"anullsrc=r={_AUDIO_RATE}:cl=stereo"]
            audio_input = next_input
            next_input += 1
        chains.append(
            f"[{audio_input}:a]atrim=duration={duration},asetpts=PTS-STARTPTS,"
            f"aresample={_AUDIO_RATE},aformat=sample_fmts=fltp:channel_layouts=stereo[a{index}]"
        )
        labels.append(f"[v{index}][a{index}]")
    chains.append(f"{''.join(labels)}concat=n={len(plan.parts)}:v=1:a=1[v][a]")

    argv += ["-filter_complex", ";".join(chains), "-map", "[v]", "-map", "[a]"]
    argv += [
        "-c:v",
        "libx264",
        "-crf",
        "20",
        "-preset",
        "medium",
        "-pix_fmt",
        "yuv420p",
    ]
    argv += ["-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(partial)]
    return argv


def _probe_sources(plan: EditPlan, probe: Probe) -> dict[Path, RenderInfo]:
    infos: dict[Path, RenderInfo] = {}
    for part in plan.parts:
        if part.source in infos:
            continue
        try:
            infos[part.source] = probe(part.source)
        except (RuntimeError, ValueError) as exc:
            raise RenderError(f"Cannot read {part.source.name}: {exc}") from exc
    return infos


def _check_result(partial: Path, expected: float, probe: Probe) -> float:
    try:
        info = probe(partial)
    except (RuntimeError, ValueError) as exc:
        raise RenderError(f"The rendered film cannot be read: {exc}") from exc
    if not info.has_audio:
        raise RenderError("The rendered film has no sound track.")
    if abs(info.duration_seconds - expected) > FILM_DURATION_TOLERANCE_S:
        raise RenderError(
            f"The rendered film is {info.duration_seconds:.1f}s long, expected {expected:.1f}s."
        )
    return info.duration_seconds


_REQUIRED_ENCODERS = ("libx264", "aac")


def missing_encoders(
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> list[str]:
    """Names of required encoders this ffmpeg build lacks (empty when all are present)."""
    try:
        completed = run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return list(_REQUIRED_ENCODERS)
    available = {
        line.split()[1]
        for line in completed.stdout.splitlines()
        if len(line.split()) > 1
    }
    return [name for name in _REQUIRED_ENCODERS if name not in available]

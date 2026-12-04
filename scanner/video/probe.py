from __future__ import annotations

import json
import logging
import subprocess
from fractions import Fraction
from pathlib import Path

from scanner.models import RenderInfo, VideoMeta

logger = logging.getLogger(__name__)


def probe_video(path: str | Path) -> VideoMeta:
    """Run ffprobe on *path* and return a VideoMeta.

    Raises:
        RuntimeError: if ffprobe fails or the output cannot be parsed.
            Callers should catch this, log at ERROR, and skip the file.
    """
    path = str(path)
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v", "quiet",
                "-print_format", "json",
                "-show_streams",
                "-show_format",
                path,
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired) as exc:
        logger.error("ffprobe failed for %s: %s", path, exc)
        raise RuntimeError(f"ffprobe failed for {path}") from exc

    try:
        data = json.loads(result.stdout)
        fmt = data.get("format", {})
        video_stream = next(
            s for s in data.get("streams", []) if s.get("codec_type") == "video"
        )

        raw_duration = fmt.get("duration") or video_stream.get("duration")
        if raw_duration is None:
            raise ValueError("duration not found in format or video stream")
        duration = float(raw_duration)
        fps = float(Fraction(video_stream["r_frame_rate"]))
        width = int(video_stream["width"])
        height = int(video_stream["height"])
        codec = video_stream["codec_name"]
    except (KeyError, StopIteration, ValueError, json.JSONDecodeError) as exc:
        logger.error("Failed to parse ffprobe output for %s: %s", path, exc)
        raise RuntimeError(f"Failed to parse ffprobe output for {path}") from exc

    return VideoMeta(
        path=path,
        duration=duration,
        fps=fps,
        width=width,
        height=height,
        codec=codec,
    )


_HDR_TRANSFERS = frozenset({"smpte2084", "arib-std-b67"})


def probe_render_info(path: str | Path) -> RenderInfo:
    """Run ffprobe on *path* and return what the film renderer needs.

    Rotation is normalised to 0, 90, 180 or 270 (a display-matrix value of -90 becomes 270).

    Raises:
        RuntimeError: if ffprobe fails, there is no video stream, or the output is unusable.
    """
    path = str(path)
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v", "quiet",
                "-print_format", "json",
                "-show_streams",
                "-show_format",
                path,
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired) as exc:
        logger.error("ffprobe failed for %s: %s", path, exc)
        raise RuntimeError(f"ffprobe failed for {path}") from exc

    try:
        data = json.loads(result.stdout)
        streams = data.get("streams", [])
        video_stream = next(s for s in streams if s.get("codec_type") == "video")
        raw_duration = data.get("format", {}).get("duration") or video_stream.get("duration")
        if raw_duration is None:
            raise ValueError("duration not found in format or video stream")
        return RenderInfo(
            duration_seconds=float(raw_duration),
            width=int(video_stream["width"]),
            height=int(video_stream["height"]),
            rotation=_normalise_rotation(video_stream),
            has_audio=any(s.get("codec_type") == "audio" for s in streams),
            hdr=video_stream.get("color_transfer") in _HDR_TRANSFERS,
        )
    except (KeyError, StopIteration, ValueError, TypeError, json.JSONDecodeError) as exc:
        logger.error("Failed to parse ffprobe output for %s: %s", path, exc)
        raise RuntimeError(f"Failed to parse ffprobe output for {path}") from exc


def _normalise_rotation(video_stream: dict[str, object]) -> int:
    """Rotation in degrees (0, 90, 180, 270) from display-matrix side data or the rotate tag."""
    raw: object = None
    for side_data in video_stream.get("side_data_list") or []:  # type: ignore[attr-defined]
        if isinstance(side_data, dict) and "rotation" in side_data:
            raw = side_data["rotation"]
            break
    if raw is None:
        tags = video_stream.get("tags")
        if isinstance(tags, dict):
            raw = tags.get("rotate")
    if raw is None:
        return 0
    degrees = round(float(raw)) % 360  # type: ignore[arg-type]
    if degrees not in (0, 90, 180, 270):
        raise ValueError(f"unsupported rotation {raw}")
    return degrees

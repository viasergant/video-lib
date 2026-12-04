from __future__ import annotations

import logging
from pathlib import Path

from scanner.config import (
    FILM_FRAME_LINE_CHARS,
    FILM_SPEECH_LINE_CHARS,
    FILM_SUMMARY_CHARS,
    FILM_TRIMMED_LINES_PER_VIDEO,
    SUPPORTED_EXTENSIONS,
)
from scanner.film.models import LibraryVideo
from scanner.output.sidecar import read_sidecar
from scanner.utils.sampling import subsample_evenly

logger = logging.getLogger(__name__)


def load_library(
    folder: Path, recursive: bool = False
) -> tuple[list[LibraryVideo], int]:
    """Load every video that has a readable description sidecar.

    Videos are numbered ``v01``, ``v02``, ... in sorted file-name order.

    Returns:
        The loaded videos and the number of videos skipped for lack of a usable sidecar.
    """
    glob = folder.rglob if recursive else folder.glob
    paths = sorted(
        p.resolve()
        for p in glob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    loaded: list[tuple[Path, object]] = []
    skipped = 0
    for path in paths:
        analysis = read_sidecar(path)
        if analysis is None or analysis.duration_seconds <= 0:
            skipped += 1
            logger.debug("No usable sidecar for %s", path.name)
            continue
        loaded.append((path, analysis))

    width = max(2, len(str(len(loaded))))
    videos = [
        LibraryVideo(
            id=f"v{index:0{width}d}",
            path=path,
            duration_seconds=analysis.duration_seconds,  # type: ignore[attr-defined]
            description=analysis.description,  # type: ignore[attr-defined]
            frame_events=[e for e in analysis.events if e.type == "custom"],  # type: ignore[attr-defined]
            speech=list(analysis.transcript),  # type: ignore[attr-defined]
        )
        for index, (path, analysis) in enumerate(loaded, start=1)
    ]
    return videos, skipped


def build_footage_list(
    videos: list[LibraryVideo], max_chars: int
) -> tuple[str, list[LibraryVideo]]:
    """Render the footage list for the planning prompt.

    Trimming order when over *max_chars* (research R2): speech lines beyond 6 per video,
    then frame lines thinned evenly to 6 per video, then the longest blocks are excluded.

    Returns:
        The text and the videos that had to be excluded (empty when everything fits).
    """
    cap = FILM_TRIMMED_LINES_PER_VIDEO
    for speech_cap, frame_cap in ((None, None), (cap, None), (cap, cap)):
        blocks = [_block(v, speech_cap, frame_cap) for v in videos]
        if _joined_length(blocks) <= max_chars:
            return "\n".join(blocks), []

    excluded: list[LibraryVideo] = []
    kept = list(zip(videos, blocks, strict=True))
    while kept and _joined_length([b for _, b in kept]) > max_chars:
        longest = max(kept, key=lambda pair: len(pair[1]))
        kept.remove(longest)
        excluded.append(longest[0])
    return "\n".join(b for _, b in kept), excluded


def _joined_length(blocks: list[str]) -> int:
    return sum(len(b) + 1 for b in blocks)


def _block(video: LibraryVideo, speech_cap: int | None, frame_cap: int | None) -> str:
    lines = [
        f"## {video.id} duration={video.duration_seconds:.1f}s",
        f"Summary: {_clip(video.description, FILM_SUMMARY_CHARS)}",
    ]
    frames = sorted(video.frame_events, key=lambda e: e.timestamp_seconds)
    if frame_cap is not None:
        frames = subsample_evenly(frames, frame_cap)
    lines += [
        f"[{int(e.timestamp_seconds)}s] {_clip(e.description, FILM_FRAME_LINE_CHARS)}"
        for e in frames
    ]
    speech = sorted(video.speech, key=lambda s: s.start)
    if speech_cap is not None:
        speech = speech[:speech_cap]
    lines += [
        f"[{int(s.start)}-{int(s.end)}s] says: {_clip(s.text, FILM_SPEECH_LINE_CHARS)}"
        for s in speech
    ]
    return "\n".join(lines)


def _clip(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit]

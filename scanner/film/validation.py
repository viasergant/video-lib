from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from scanner.config import FILM_DURATION_TOLERANCE_S, FILM_PART_END_CLAMP_S
from scanner.errors import PlanFileError
from scanner.film.models import EditPlan, LibraryVideo, Part
from scanner.models import RenderInfo


@dataclass(frozen=True)
class Candidate:
    """A part as the planning model proposed it (video id, not yet a path)."""

    video: str
    start: float
    end: float
    reason: str = ""


def validate_parts(
    candidates: list[Candidate], library: list[LibraryVideo]
) -> tuple[list[Part], list[str]]:
    """Keep the valid candidates and explain every dropped one.

    ``Part.source`` is resolved from the video id, ``Part.start`` must be at least 0 and
    ``Part.end`` must be after ``Part.start`` and within the real duration (an overrun of
    up to ``FILM_PART_END_CLAMP_S`` is clamped). Positions in messages are 1-based.

    Returns:
        The accepted parts in the given order and one message per dropped candidate.
    """
    by_id = {video.id: video for video in library}
    accepted: list[Part] = []
    messages: list[str] = []
    for position, candidate in enumerate(candidates, start=1):
        video = by_id.get(candidate.video)
        problem = _problem(candidate, video)
        end = candidate.end
        if problem is None and video is not None and end > video.duration_seconds:
            end = video.duration_seconds
        if problem is None and video is not None:
            problem = _overlap_problem(video, candidate.start, end, accepted)
        if problem is not None or video is None:
            messages.append(f"part {position} dropped: {problem}.")
            continue
        accepted.append(Part(video.path, candidate.start, end, candidate.reason))
    return accepted, messages


def _problem(candidate: Candidate, video: LibraryVideo | None) -> str | None:
    if video is None:
        return f"unknown video id {candidate.video!r}"
    if candidate.start < 0:
        return f"starts at {candidate.start:.1f}s, before the beginning of {video.id}"
    if candidate.end <= candidate.start:
        return f"ends at {candidate.end:.1f}s, not after its start at {candidate.start:.1f}s"
    if candidate.end > video.duration_seconds + FILM_PART_END_CLAMP_S:
        return (
            f"ends at {candidate.end:.1f}s but {video.id} is "
            f"{video.duration_seconds:.1f}s long"
        )
    if candidate.start >= video.duration_seconds:
        return f"starts at {candidate.start:.1f}s but {video.id} is {video.duration_seconds:.1f}s long"
    return None


def _overlap_problem(
    video: LibraryVideo, start: float, end: float, accepted: list[Part]
) -> str | None:
    for other in accepted:
        if other.source == video.path and start < other.end and other.start < end:
            return (
                f"overlaps an earlier part of {video.id} "
                f"({other.start:.1f}-{other.end:.1f}s)"
            )
    return None


def check_plan_for_build(
    plan: EditPlan,
    probe: Callable[[Path], RenderInfo],
    sidecar_duration: Callable[[Path], float | None],
) -> None:
    """Refuse a plan whose parts cannot be cut from the videos as they are now.

    Checks ``EditPlan.parts`` in order; for each ``Part.source`` the file must exist and be
    readable, ``Part.end`` must lie within the real duration (``FILM_PART_END_CLAMP_S``
    overrun allowed), the real duration must match the description sidecar (when one exists)
    within ``FILM_DURATION_TOLERANCE_S``, and parts of one source must not overlap.

    Raises:
        PlanFileError: for the first faulty part; the message names its position and file.
    """
    earlier: list[tuple[int, Part]] = []
    for position, part in enumerate(plan.parts, start=1):
        label = f"Part {position} ({part.source.name})"
        if not part.source.is_file():
            raise PlanFileError(f"{label}: file not found.")
        try:
            real = probe(part.source).duration_seconds
        except (RuntimeError, ValueError) as exc:
            raise PlanFileError(f"{label}: cannot be read: {exc}") from exc
        if part.end > real + FILM_PART_END_CLAMP_S:
            raise PlanFileError(
                f"{label}: ends at {part.end:.1f}s but the video is {real:.1f}s long."
            )
        described = sidecar_duration(part.source)
        if described is not None and abs(real - described) > FILM_DURATION_TOLERANCE_S:
            raise PlanFileError(
                f"{label}: the video is {real:.1f}s long but its description says "
                f"{described:.1f}s; it differs from its description. Run 'scan' again."
            )
        for other_position, other in earlier:
            if (
                other.source == part.source
                and part.start < other.end
                and other.start < part.end
            ):
                raise PlanFileError(f"{label}: overlaps part {other_position}.")
        earlier.append((position, part))

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Protocol

from scanner.config import FILM_CONTEXT_MAX_CHARS, FILM_LENGTH_TOLERANCE
from scanner.errors import PlanningError
from scanner.film.library import build_footage_list
from scanner.film.models import EditPlan, FilmRequest, LibraryVideo, Part
from scanner.film.validation import Candidate, validate_parts

logger = logging.getLogger(__name__)

_MIN_PART_SECONDS = 0.5


class TextPlanner(Protocol):
    """Anything that answers a text prompt with text (the Claude CLI in production)."""

    def complete(self, prompt: str) -> str: ...


@dataclass(frozen=True)
class PlanOutcome:
    """A finished plan plus the messages the user should see about it."""

    plan: EditPlan
    warnings: list[str]


def plan_film(
    request: FilmRequest, library: list[LibraryVideo], planner: TextPlanner
) -> PlanOutcome:
    """Ask the planner for an edit plan and validate it.

    At most one corrective request is made, and only when no valid part remains.

    Raises:
        PlanningError: when the footage does not fit the scenario or no valid plan emerged.
        UsageLimitReached, VisionBackendError: propagated unchanged from the planner.
    """
    footage, excluded = build_footage_list(library, FILM_CONTEXT_MAX_CHARS)
    usable = [video for video in library if video not in excluded]
    warnings = [
        f"{video.id} left out of the planning request (too much text for one request)."
        for video in excluded
    ]
    prompt = _build_prompt(request, footage)
    logger.debug(
        "Planning request: %d videos, %d prompt chars", len(usable), len(prompt)
    )

    problems: list[str] = []
    best: tuple[str, list[Part], list[str]] | None = None
    for attempt in (1, 2):
        message = prompt if not problems else _retry_prompt(prompt, problems)
        answer = planner.complete(message)
        title, candidates, problem = _parse_answer(answer)
        if problem and not candidates:
            raise PlanningError(f"The footage does not match the scenario: {problem}")
        parts, dropped = validate_parts(candidates, usable)
        if parts:
            best = (title, parts, dropped)
            issues = _fit_problems(parts, request)
            if not issues or attempt == 2:
                break
            problems = dropped + issues
        else:
            logger.warning("Planning answer %d had no valid part", attempt)
            if best is not None:
                break
            problems = dropped or ["the answer contained no parts"]
    if best is None:
        raise PlanningError("The planning model did not return a usable plan.")

    title, parts, dropped = best
    warnings.extend(dropped)
    plan = _fit_to_request(request, title, parts, usable, warnings)
    return PlanOutcome(plan, warnings)


def _fit_problems(parts: list[Part], request: FilmRequest) -> list[str]:
    """Problems with the part count (``FilmRequest.max_parts``) and total length."""
    issues: list[str] = []
    if len(parts) > request.max_parts:
        issues.append(f"too many parts: {len(parts)}, limit {request.max_parts}")
    total = sum(part.length for part in parts)
    tolerance = request.target_seconds * FILM_LENGTH_TOLERANCE
    if abs(total - request.target_seconds) > tolerance:
        issues.append(
            f"total length was {total:.0f}s, wanted about {request.target_seconds:.0f}s "
            f"(+/-{FILM_LENGTH_TOLERANCE:.0%})"
        )
    return issues


def _fit_to_request(
    request: FilmRequest,
    title: str,
    parts: list[Part],
    usable: list[LibraryVideo],
    warnings: list[str],
) -> EditPlan:
    """Enforce the part limit, trim an overlong plan from the end, warn about a short one."""
    if len(parts) > request.max_parts:
        warnings.append(
            f"{len(parts)} parts were planned; only the first {request.max_parts} are used."
        )
        parts = parts[: request.max_parts]
    parts = _trim_to_target(parts, request.target_seconds)
    plan = EditPlan(
        scenario=request.scenario,
        target_seconds=request.target_seconds,
        max_parts=request.max_parts,
        title=title,
        parts=parts,
    )
    footage = sum(video.duration_seconds for video in usable)
    if plan.total_seconds < request.target_seconds * (1 - FILM_LENGTH_TOLERANCE):
        reason = (
            f"the footage totals {footage:.1f}s"
            if footage < request.target_seconds
            else "the planner returned less"
        )
        warnings.append(
            f"The film is {plan.total_seconds:.1f}s, shorter than the target of "
            f"{request.target_seconds:.1f}s: {reason}."
        )
    return plan


def _trim_to_target(parts: list[Part], target: float) -> list[Part]:
    """Cut an overlong plan down to *target* seconds, working from the last part backwards."""
    excess = sum(part.length for part in parts) - target
    if excess <= target * FILM_LENGTH_TOLERANCE:
        return parts
    kept = list(parts)
    while len(kept) > 1 and kept[-1].length <= excess:
        excess -= kept.pop().length
    last = kept[-1]
    remaining = last.length - excess
    if remaining >= _MIN_PART_SECONDS:
        kept[-1] = Part(last.source, last.start, last.start + remaining, last.reason)
    elif len(kept) > 1:
        kept.pop()
    return kept


def _build_prompt(request: FilmRequest, footage: str) -> str:
    return (
        "Build an edit plan for a film made only from the videos listed under FOOTAGE.\n\n"
        f"SCENARIO:\n{request.scenario.strip()}\n\n"
        f"Wanted film length: about {request.target_seconds:g} seconds. "
        f"Use at most {request.max_parts} parts.\n\n"
        "Rules:\n"
        "- Use only the listed video ids and times.\n"
        "- For every part 0 <= start < end <= the video's duration, in seconds.\n"
        "- Parts of one video must not overlap.\n"
        "- Follow the story order of the scenario.\n"
        "- If the footage cannot serve the scenario at all, reply with "
        '{"parts": [], "problem": "<what is missing>"} instead of padding the film.\n'
        "- Reply with JSON only, shaped like "
        '{"title": "text", "parts": [{"video": "v01", "start": 0.0, "end": 5.0, '
        '"reason": "text"}]}\n\n'
        f"FOOTAGE:\n{footage}\n"
    )


def _retry_prompt(prompt: str, problems: list[str]) -> str:
    listed = "\n".join(f"- {problem}" for problem in problems)
    return (
        f"{prompt}\nYour previous answer had these problems:\n{listed}\n"
        "Return a corrected full answer, JSON only."
    )


def _parse_answer(answer: str) -> tuple[str, list[Candidate], str]:
    """Extract the first JSON object holding a ``parts`` list.

    Returns:
        Title, the candidate parts and the model's ``problem`` text (empty when absent).
    """
    decoder = json.JSONDecoder()
    position = answer.find("{")
    while position != -1:
        try:
            value, _end = decoder.raw_decode(answer[position:])
        except json.JSONDecodeError:
            position = answer.find("{", position + 1)
            continue
        if isinstance(value, dict) and isinstance(value.get("parts"), list):
            problem = value.get("problem")
            return (
                str(value.get("title", "")),
                _candidates(value["parts"]),
                problem if isinstance(problem, str) else "",
            )
        position = answer.find("{", position + 1)
    return "", [], ""


def _candidates(raw_parts: list[object]) -> list[Candidate]:
    candidates: list[Candidate] = []
    for raw in raw_parts:
        if not isinstance(raw, dict):
            candidates.append(Candidate("", 0.0, 0.0))
            continue
        start, end = raw.get("start"), raw.get("end")
        numbers = all(
            isinstance(v, (int, float)) and not isinstance(v, bool)
            for v in (start, end)
        )
        candidates.append(
            Candidate(
                video=str(raw.get("video", "")),
                start=float(start) if numbers else 0.0,  # type: ignore[arg-type]
                end=float(end) if numbers else 0.0,  # type: ignore[arg-type]
                reason=str(raw.get("reason", "")),
            )
        )
    return candidates

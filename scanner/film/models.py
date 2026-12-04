from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from scanner.config import FILM_MAX_PARTS_LIMIT, FILM_MAX_SCENARIO_CHARS
from scanner.models import Event, TranscriptSegment

PLAN_VERSION: int = 1


@dataclass(frozen=True)
class Part:
    """One chosen slice of one source video."""

    source: Path
    start: float
    end: float
    reason: str = ""

    def __post_init__(self) -> None:
        if not self.source.is_absolute():
            raise ValueError("source must be an absolute path")
        if self.start < 0:
            raise ValueError("start must be at least 0")
        if self.end <= self.start:
            raise ValueError("end must be greater than start")

    @property
    def length(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class LibraryVideo:
    """An analyzed video as the planner sees it."""

    id: str
    path: Path
    duration_seconds: float
    description: str
    frame_events: list[Event] = field(default_factory=list)
    speech: list[TranscriptSegment] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.id:
            raise ValueError("id must not be empty")
        if self.duration_seconds <= 0:
            raise ValueError("duration_seconds must be greater than 0")


@dataclass(frozen=True)
class EditPlan:
    """An ordered list of parts that make up the film."""

    scenario: str
    target_seconds: float
    max_parts: int
    title: str
    parts: list[Part]
    version: int = PLAN_VERSION

    def __post_init__(self) -> None:
        if self.version != PLAN_VERSION:
            raise ValueError(f"unsupported plan version {self.version}")
        if not self.parts:
            raise ValueError("a plan needs at least one part")
        if len(self.parts) > self.max_parts:
            raise ValueError(
                f"plan has {len(self.parts)} parts, the limit is {self.max_parts}"
            )

    @property
    def total_seconds(self) -> float:
        return sum(part.length for part in self.parts)


@dataclass(frozen=True)
class FilmRequest:
    """What the user asked for (validated values only)."""

    folder: Path
    output: Path
    scenario: str
    target_seconds: float
    max_parts: int
    recursive: bool = False
    force: bool = False
    plan_only: bool = False
    plan_path: Path | None = None

    def __post_init__(self) -> None:
        if self.plan_path is not None and self.plan_only:
            raise ValueError("plan_only and plan_path cannot be combined")
        if self.plan_path is None:
            text = self.scenario.strip()
            if not text:
                raise ValueError("scenario must not be empty")
            if len(text) > FILM_MAX_SCENARIO_CHARS:
                raise ValueError(
                    f"scenario is longer than {FILM_MAX_SCENARIO_CHARS} characters"
                )
        if self.target_seconds <= 0:
            raise ValueError("target_seconds must be greater than 0")
        if not 1 <= self.max_parts <= FILM_MAX_PARTS_LIMIT:
            raise ValueError(f"max_parts must be between 1 and {FILM_MAX_PARTS_LIMIT}")

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass
class VideoMeta:
    path: str
    duration: float
    fps: float
    width: int
    height: int
    codec: str


@dataclass
class TranscriptSegment:
    start: float
    end: float
    text: str


@dataclass
class Event:
    timestamp_seconds: float
    timestamp_formatted: str  # "HH:MM:SS"
    type: Literal["scene_change", "speech", "object", "custom"]
    description: str


@dataclass
class VideoAnalysis:
    file: str
    duration_seconds: float
    analyzed_at: str  # ISO 8601 UTC
    model: str
    description: str
    events: list[Event] = field(default_factory=list)
    transcript: list[TranscriptSegment] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "file": self.file,
            "duration_seconds": self.duration_seconds,
            "analyzed_at": self.analyzed_at,
            "model": self.model,
            "description": self.description,
            "events": [
                {
                    "timestamp_seconds": e.timestamp_seconds,
                    "timestamp_formatted": e.timestamp_formatted,
                    "type": e.type,
                    "description": e.description,
                }
                for e in self.events
            ],
            "transcript": [
                {"start": s.start, "end": s.end, "text": s.text}
                for s in self.transcript
            ],
        }


@dataclass(frozen=True)
class RenderInfo:
    """What the film renderer needs to know about one source video."""

    duration_seconds: float
    width: int
    height: int
    rotation: int  # 0, 90, 180 or 270 (clockwise degrees applied on display)
    has_audio: bool
    hdr: bool

    def __post_init__(self) -> None:
        if self.rotation not in (0, 90, 180, 270):
            raise ValueError("rotation must be 0, 90, 180 or 270")
        if self.duration_seconds <= 0:
            raise ValueError("duration_seconds must be greater than 0")

    @property
    def is_upright(self) -> bool:
        """True when the stored picture is turned a quarter on display."""
        return self.rotation in (90, 270)

    @property
    def displayed_size(self) -> tuple[int, int]:
        """Width and height as a player shows the picture (rotation applied)."""
        if self.is_upright:
            return self.height, self.width
        return self.width, self.height

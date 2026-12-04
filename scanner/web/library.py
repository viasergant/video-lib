from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scanner.config import SUPPORTED_EXTENSIONS, WEB_RAW_SIDECAR_MAX_BYTES
from scanner.output.sidecar import read_sidecar, sidecar_path
from scanner.video.probe import probe_video

logger = logging.getLogger(__name__)

_PROBE_WORKERS = 4
_PARTIAL_SUFFIX = ".partial.mp4"
_PLAN_SUFFIX = ".plan.json"


@dataclass(frozen=True)
class VideoEntry:
    """One source video as listed on the page."""

    id: str
    name: str
    path: Path
    size_bytes: int
    duration_seconds: float | None
    analyzed: bool


class DurationCache:
    """Remember probed lengths by path and modification time (thread-safe)."""

    def __init__(self) -> None:
        self._values: dict[tuple[Path, float], float | None] = {}
        self._lock = threading.Lock()

    def get(
        self, path: Path, mtime: float, probe: Callable[[Path], float]
    ) -> float | None:
        key = (path, mtime)
        with self._lock:
            if key in self._values:
                return self._values[key]
        try:
            value: float | None = probe(path)
        except (RuntimeError, OSError, ValueError):
            value = None
        with self._lock:
            self._values[key] = value
        return value


def _probe_duration(path: Path) -> float:
    return probe_video(path).duration


def list_videos(
    folder: Path,
    recursive: bool = False,
    probe: Callable[[Path], float] = _probe_duration,
    cache: DurationCache | None = None,
) -> list[VideoEntry]:
    """List the supported videos of *folder*, sorted by name, with ids ``v01``, ``v02``, ...

    The length comes from the description sidecar when there is one, otherwise from *probe*.
    """
    cache = cache if cache is not None else DurationCache()
    root = folder.resolve()
    glob = root.rglob if recursive else root.glob
    paths = sorted(
        p for p in glob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    width = max(2, len(str(len(paths))))

    def build(item: tuple[int, Path]) -> VideoEntry:
        index, path = item
        stat = path.stat()
        analysis = read_sidecar(path)
        if analysis is not None:
            duration: float | None = analysis.duration_seconds
        else:
            duration = cache.get(path, stat.st_mtime, probe)
        return VideoEntry(
            id=f"v{index:0{width}d}",
            name=path.relative_to(root).as_posix(),
            path=path,
            size_bytes=stat.st_size,
            duration_seconds=duration,
            analyzed=analysis is not None,
        )

    with ThreadPoolExecutor(max_workers=_PROBE_WORKERS) as pool:
        return list(pool.map(build, enumerate(paths, start=1)))


def read_sidecar_view(path: Path) -> dict[str, Any] | None:
    """The sidecar of *path* shaped for display, or None when the video has no sidecar.

    Raises:
        ValueError: when the sidecar exists but cannot be read as a sidecar.
    """
    side = sidecar_path(path)
    try:
        with side.open("rb") as handle:
            raw_bytes = handle.read(WEB_RAW_SIDECAR_MAX_BYTES + 1)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ValueError(f"Cannot read {side.name}: {exc}") from exc

    truncated = len(raw_bytes) > WEB_RAW_SIDECAR_MAX_BYTES
    raw = raw_bytes[:WEB_RAW_SIDECAR_MAX_BYTES].decode("utf-8", errors="replace")
    if truncated:
        raw += "\n... (cut: the file is larger than 2 MB)"
    analysis = read_sidecar(path)
    if analysis is None:
        raise ValueError(f"{side.name} is not a valid description file")
    return {
        "description": analysis.description,
        "model": analysis.model,
        "analyzed_at": analysis.analyzed_at,
        "events": [
            {
                "timestamp_seconds": e.timestamp_seconds,
                "timestamp_formatted": e.timestamp_formatted,
                "type": e.type,
                "description": e.description,
            }
            for e in analysis.events
        ],
        "transcript": [
            {"start": s.start, "end": s.end, "text": s.text}
            for s in analysis.transcript
        ],
        "raw": raw,
    }


def list_films(output_dir: Path) -> list[dict[str, Any]]:
    """Finished films in *output_dir* (partial files are ignored), newest first."""
    if not output_dir.is_dir():
        return []
    films = []
    for path in output_dir.glob("*.mp4"):
        if path.name.endswith(_PARTIAL_SUFFIX) or path.name.startswith("."):
            continue
        stat = path.stat()
        plan = path.with_name(f"{path.stem}{_PLAN_SUFFIX}")
        films.append(
            {
                "name": path.name,
                "plan_name": plan.name if plan.is_file() else None,
                "size_bytes": stat.st_size,
                "modified": datetime.fromtimestamp(
                    stat.st_mtime, tz=timezone.utc
                ).isoformat(),
            }
        )
    return sorted(films, key=lambda f: f["modified"], reverse=True)


def list_plans(output_dir: Path) -> list[str]:
    """Names of the plan files in *output_dir*, newest first (a plan may have no film)."""
    if not output_dir.is_dir():
        return []
    plans = [
        path
        for path in output_dir.glob(f"*{_PLAN_SUFFIX}")
        if not path.name.startswith(".") and path.is_file()
    ]
    return [
        p.name for p in sorted(plans, key=lambda p: p.stat().st_mtime, reverse=True)
    ]


def read_plan_json(output_dir: Path, plan_name: str) -> Any:
    """The parsed content of a plan file in *output_dir*; None when it does not exist."""
    path = output_dir / plan_name
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read {plan_name}: {exc}") from exc

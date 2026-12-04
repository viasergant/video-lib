from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from scanner.errors import PlanFileError
from scanner.film.models import PLAN_VERSION, EditPlan, Part


def write_plan(plan: EditPlan, path: Path) -> None:
    """Write *plan* to *path* atomically (temp file in the same folder, then replace)."""
    document = {
        "version": plan.version,
        "scenario": plan.scenario,
        "target_seconds": plan.target_seconds,
        "max_parts": plan.max_parts,
        "title": plan.title,
        "parts": [
            {
                "source": str(part.source),
                "start": part.start,
                "end": part.end,
                "reason": part.reason,
            }
            for part in plan.parts
        ],
    }
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(document, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def read_plan(path: Path, default_max_parts: int | None = None) -> EditPlan:
    """Read a plan file.

    Raises:
        PlanFileError: when the file is unreadable or breaks the plan-file contract.
            The message names the faulty part by position.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise PlanFileError(f"Cannot read plan file {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise PlanFileError(f"Plan file {path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise PlanFileError(f"Plan file {path} must contain a JSON object")

    version = data.get("version")
    if version != PLAN_VERSION:
        raise PlanFileError(f"unsupported plan version {version}")
    raw_parts = data.get("parts")
    if not isinstance(raw_parts, list) or not raw_parts:
        raise PlanFileError("plan has no parts")

    parts = [_read_part(index, raw) for index, raw in enumerate(raw_parts, start=1)]
    max_parts = _number(data.get("max_parts"), default_max_parts or len(parts))
    try:
        return EditPlan(
            scenario=str(data.get("scenario", "")),
            target_seconds=float(_number(data.get("target_seconds"), 0.0)),
            max_parts=int(max_parts),
            title=str(data.get("title", "")),
            parts=parts,
        )
    except ValueError as exc:
        raise PlanFileError(str(exc)) from exc


def _number(value: object, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return float(value)


def _read_part(position: int, raw: object) -> Part:
    if not isinstance(raw, dict):
        raise PlanFileError(f"Part {position}: must be an object")
    source = raw.get("source")
    if not isinstance(source, str) or not Path(source).is_absolute():
        raise PlanFileError(f"Part {position}: 'source' must be an absolute path")
    start, end = raw.get("start"), raw.get("end")
    for name, value in (("start", start), ("end", end)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise PlanFileError(
                f"Part {position} ({Path(source).name}): '{name}' must be a number"
            )
    try:
        return Part(
            source=Path(source),
            start=float(start),  # type: ignore[arg-type]
            end=float(end),  # type: ignore[arg-type]
            reason=str(raw.get("reason", "")),
        )
    except ValueError as exc:
        raise PlanFileError(f"Part {position} ({Path(source).name}): {exc}") from exc

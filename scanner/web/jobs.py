from __future__ import annotations

import copy
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from scanner.config import (
    CLIP_FOLDER_MAX_CHARS,
    FILM_DEFAULT_MAX_PARTS,
    FILM_DEFAULT_TARGET_SECONDS,
    FILM_MAX_PARTS_LIMIT,
    FILM_MAX_SCENARIO_CHARS,
    WEB_CANCEL_GRACE_S,
    WEB_FILM_NAME_MAX_CHARS,
)
from scanner.errors import PlanFileError
from scanner.film.clips import (
    CLIP_CUTTING,
    CLIP_DONE,
    CLIP_FAILED,
    CLIP_WAITING,
    Clip,
    existing_outputs,
    plan_clips,
)
from scanner.film.plan_io import read_plan
from scanner.output.sidecar import sidecar_path
from scanner.web.library import VideoEntry, read_plan_json

logger = logging.getLogger(__name__)

_STRIPPED_ENV_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
_FILM_NAME = re.compile(r"[A-Za-z0-9 _.\-]+\.mp4")
_PLAN_NAME = re.compile(r"[A-Za-z0-9 _.\-]+\.plan\.json")
_PROCESSING = re.compile(r"Processing (.+) \.\.\.$")
_FAILED = re.compile(r"Failed to process (.+)$")
_CLIP_START = re.compile(r"Clip (\d+)/(\d+): (.+)$")
_CLIP_FAILED = re.compile(r"Clip (\d+) \((.+?)\): (.+)$")
_FAILURE_REASON_CHARS = 300
_ESCALATION_WAIT_S = 5.0
_EXIT_USAGE_LIMIT = 2

JOB_RUNNING = "running"
JOB_SUCCEEDED = "succeeded"
JOB_FAILED = "failed"
JOB_CANCELLED = "cancelled"
JOB_INCOMPLETE = "incomplete"
JOB_USAGE_LIMIT = "stopped_usage_limit"


class JobBusyError(Exception):
    """A job is already running."""

    def __init__(self, job: dict[str, Any]) -> None:
        super().__init__("A job is already running")
        self.job = job


class NoJobRunningError(Exception):
    """Cancel was requested while no job runs."""


class NothingToAnalyzeError(Exception):
    """Every video is already analyzed."""


class RequestError(Exception):
    """A request field is invalid; ``field`` names it."""

    def __init__(self, field_name: str, message: str) -> None:
        super().__init__(message)
        self.field = field_name


class ExistsError(Exception):
    """Output files exist and the user has not confirmed overwriting them."""

    def __init__(self, names: list[str]) -> None:
        super().__init__("exists")
        self.names = names


class ChildProcess(Protocol):
    """The part of a child process the job manager uses (injectable for tests)."""

    stdout: Any

    def wait(self, timeout: float | None = None) -> int: ...
    def interrupt(self) -> None: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...


Launcher = Callable[[list[str], dict[str, str]], ChildProcess]


class PopenChild:
    """A real child in its own process group, so signals reach ffmpeg too."""

    def __init__(self, argv: list[str], env: dict[str, str]) -> None:
        self._proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            start_new_session=True,
        )
        self.stdout = self._proc.stdout

    def wait(self, timeout: float | None = None) -> int:
        return self._proc.wait(timeout=timeout)

    def _signal_group(self, sig: int) -> None:
        try:
            os.killpg(self._proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    def interrupt(self) -> None:
        self._signal_group(signal.SIGINT)

    def terminate(self) -> None:
        self._signal_group(signal.SIGTERM)

    def kill(self) -> None:
        self._signal_group(signal.SIGKILL)


def popen_launcher(argv: list[str], env: dict[str, str]) -> ChildProcess:
    return PopenChild(argv, env)


@dataclass
class Job:
    id: str
    kind: str
    stage: str
    state: str = JOB_RUNNING
    started_at: str = field(default_factory=lambda: _now())
    finished_at: str | None = None
    progress: dict[str, int] | None = None
    message: str = ""
    videos: list[dict[str, Any]] = field(default_factory=list)
    result: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self.__dict__)


@dataclass(frozen=True)
class FilmRequestData:
    """A validated film request."""

    scenario: str
    target_seconds: float
    max_parts: int
    name: str
    plan_only: bool
    from_plan: str | None
    overwrite: bool


@dataclass(frozen=True)
class ClipExportRequestData:
    """A validated clip export request (``data-model.md`` ``ClipExportRequest``)."""

    plan_name: str
    folder: Path
    overwrite: bool


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_film_name(name: object) -> bool:
    """True for a safe film file name (``data-model.md`` ``FilmRequest.name`` rules)."""
    return (
        isinstance(name, str)
        and _FILM_NAME.fullmatch(name) is not None
        and not name.startswith(".")
        and ".." not in name
        and len(name) <= WEB_FILM_NAME_MAX_CHARS
    )


def is_plan_name(name: object) -> bool:
    """True for a safe plan file name."""
    return (
        isinstance(name, str)
        and _PLAN_NAME.fullmatch(name) is not None
        and not name.startswith(".")
        and ".." not in name
    )


def validate_film_request(body: dict[str, Any], output_dir: Path) -> FilmRequestData:
    """Validate the body of ``POST /api/film`` (same limits as the ``film`` command)."""
    from_plan = body.get("from_plan")
    plan_only = _boolean(body, "plan_only")
    overwrite = _boolean(body, "overwrite")

    name = body.get("name")
    if not is_film_name(name):
        raise RequestError(
            "name",
            "Film name must end in .mp4, use letters, digits, space, - _ . only, "
            f"and be at most {WEB_FILM_NAME_MAX_CHARS} characters.",
        )
    assert isinstance(name, str)

    if from_plan is not None:
        if not is_plan_name(from_plan):
            raise RequestError("from_plan", "Invalid plan name.")
        if plan_only or str(body.get("scenario", "")).strip():
            raise RequestError(
                "from_plan",
                "A saved plan cannot be combined with a scenario or plan only.",
            )
        if not (output_dir / from_plan).is_file():
            raise RequestError("from_plan", f"Plan {from_plan} does not exist.")
        scenario = ""
    else:
        raw = body.get("scenario")
        scenario = raw.strip() if isinstance(raw, str) else ""
        if not scenario:
            raise RequestError("scenario", "Write a scenario first.")
        if len(scenario) > FILM_MAX_SCENARIO_CHARS:
            raise RequestError(
                "scenario",
                f"Scenario is longer than {FILM_MAX_SCENARIO_CHARS} characters.",
            )

    target = body.get("target_seconds", FILM_DEFAULT_TARGET_SECONDS)
    if isinstance(target, bool) or not isinstance(target, (int, float)) or target <= 0:
        raise RequestError("target_seconds", "Target length must be greater than 0.")
    max_parts = body.get("max_parts", FILM_DEFAULT_MAX_PARTS)
    if (
        isinstance(max_parts, bool)
        or not isinstance(max_parts, int)
        or not 1 <= max_parts <= FILM_MAX_PARTS_LIMIT
    ):
        raise RequestError(
            "max_parts", f"Parts must be between 1 and {FILM_MAX_PARTS_LIMIT}."
        )

    return FilmRequestData(
        scenario=scenario,
        target_seconds=float(target),
        max_parts=max_parts,
        name=name,
        plan_only=plan_only,
        from_plan=from_plan,
        overwrite=overwrite,
    )


def validate_clip_request(
    body: dict[str, Any], output_dir: Path, source_folder: Path
) -> ClipExportRequestData:
    """Validate the body of ``POST /api/clips``.

    ``ClipExportRequest.plan_name`` must be a plan in *output_dir*; ``ClipExportRequest.folder``
    is a plain name under *output_dir* or a full path and must not be, contain or lie inside
    *source_folder*; ``ClipExportRequest.overwrite`` must be a boolean.
    """
    plan_name = body.get("plan_name")
    if not is_plan_name(plan_name):
        raise RequestError("plan_name", "Choose a plan from the list.")
    assert isinstance(plan_name, str)
    if not (output_dir / plan_name).is_file():
        raise RequestError("plan_name", f"Plan {plan_name} does not exist.")
    overwrite = _boolean(body, "overwrite")
    folder = _resolve_clip_folder(body.get("folder"), output_dir, source_folder)
    return ClipExportRequestData(
        plan_name=plan_name, folder=folder, overwrite=overwrite
    )


def _resolve_clip_folder(raw: object, output_dir: Path, source_folder: Path) -> Path:
    text = raw.strip() if isinstance(raw, str) else ""
    if not text:
        raise RequestError("folder", "Type the folder for the clips.")
    if len(text) > CLIP_FOLDER_MAX_CHARS:
        raise RequestError(
            "folder", f"The folder is longer than {CLIP_FOLDER_MAX_CHARS} characters."
        )
    if "\x00" in text or "\\" in text:
        raise RequestError(
            "folder", "The folder contains characters that are not allowed."
        )
    if text.startswith("~"):
        raise RequestError(
            "folder", "Use a full path or a plain folder name; ~ is not expanded."
        )
    if text.startswith("/"):
        target = Path(text).resolve()
    else:
        for segment in text.rstrip("/").split("/"):
            if not segment or segment.startswith("."):
                raise RequestError(
                    "folder",
                    "A folder name must not be empty, start with a dot or contain '..'.",
                )
        target = (output_dir / text).resolve()
    source = source_folder.resolve()
    if (
        target == source
        or target.is_relative_to(source)
        or source.is_relative_to(target)
    ):
        raise RequestError(
            "folder",
            "The folder must not be the video folder, inside it or contain it.",
        )
    return target


def _boolean(body: dict[str, Any], key: str) -> bool:
    value = body.get(key, False)
    if not isinstance(value, bool):
        raise RequestError(key, f"{key} must be true or false.")
    return value


def _child_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in _STRIPPED_ENV_VARS}
    env["PYTHONUNBUFFERED"] = "1"
    return env


def _strip_prefix(line: str) -> str:
    for prefix in ("ERROR: ", "WARNING: "):
        if line.startswith(prefix):
            return line[len(prefix) :]
    return line


class JobManager:
    """Runs at most one ``scan`` or ``film`` child process at a time and tracks its progress."""

    def __init__(
        self,
        folder: Path,
        output_dir: Path,
        lister: Callable[[], list[VideoEntry]],
        recursive: bool = False,
        launcher: Launcher = popen_launcher,
        cancel_grace_s: float = WEB_CANCEL_GRACE_S,
    ) -> None:
        self._folder = folder.resolve()
        self._output_dir = output_dir
        self._lister = lister
        self._recursive = recursive
        self._launcher = launcher
        self._grace = cancel_grace_s
        self._lock = threading.RLock()
        self._job: Job | None = None
        self._thread: threading.Thread | None = None
        self._process: ChildProcess | None = None
        self._cancel_requested = False
        self._temp_dirs: list[Path] = []
        self._targets: list[VideoEntry] = []
        self._last_error = ""
        self._last_summary = ""
        self._failure_buffer: list[str] = []
        self._failure_index: int | None = None
        self._film: FilmRequestData | None = None
        self._clips: list[Clip] = []
        self._clip_folder: Path | None = None

    # -- queries -----------------------------------------------------------

    def current(self) -> dict[str, Any] | None:
        with self._lock:
            return self._job.to_dict() if self._job is not None else None

    def video_states(self) -> dict[str, tuple[str, str | None]]:
        """``{video id: (state, error)}`` for the videos of the current or last analyze job."""
        with self._lock:
            if self._job is None or self._job.kind != "analyze":
                return {}
            return {v["id"]: (v["state"], v["error"]) for v in self._job.videos}

    # -- starting jobs -----------------------------------------------------

    def start_analyze(self, video_id: str | None = None) -> dict[str, Any]:
        entries = self._lister()
        if video_id is not None:
            targets = [e for e in entries if e.id == video_id]
            if not targets:
                raise RequestError("video", f"Unknown video {video_id}.")
            if targets[0].analyzed:
                raise NothingToAnalyzeError("This video is already analyzed.")
        else:
            targets = [e for e in entries if not e.analyzed]
            if not targets:
                raise NothingToAnalyzeError("Every video is already analyzed.")

        argv = [
            sys.executable,
            "-c",
            "from scanner.cli import main; main()",
            "--folder",
            str(self._folder),
            "--vision-backend",
            "claude-cli",
        ]
        if self._recursive:
            argv.append("--recursive")
        if video_id is not None:
            argv += ["--only", str(targets[0].path)]

        with self._lock:
            self._ensure_idle()
            job = Job(id=uuid.uuid4().hex[:8], kind="analyze", stage="analyzing")
            job.videos = [
                {"id": t.id, "name": t.name, "state": "waiting", "error": None}
                for t in targets
            ]
            job.progress = {"done": 0, "total": len(targets)}
            self._begin(job, targets=targets)
            self._spawn(argv, self._on_analyze_line, self._finish_analyze)
            return job.to_dict()

    def start_film(self, request: FilmRequestData) -> dict[str, Any]:
        if not any(e.analyzed for e in self._lister()):
            raise RequestError("videos", "No analyzed videos. Analyze first.")
        film_path = self._output_dir / request.name
        plan_name = request.from_plan or f"{film_path.stem}.plan.json"
        existing = []
        if not request.plan_only and film_path.exists():
            existing.append(request.name)
        if request.from_plan is None and (self._output_dir / plan_name).exists():
            existing.append(plan_name)
        if existing and not request.overwrite:
            raise ExistsError(existing)

        with self._lock:
            self._ensure_idle()
            self._output_dir.mkdir(parents=True, exist_ok=True)
            argv = [
                sys.executable,
                "-m",
                "scanner.film.cli",
                "--folder",
                str(self._folder),
                "--output",
                str(film_path),
            ]
            if request.from_plan is not None:
                argv += ["--plan", str(self._output_dir / request.from_plan)]
            else:
                scenario_file = self._write_scenario(request.scenario)
                argv += [
                    "--scenario-file",
                    str(scenario_file),
                    "--target-seconds",
                    f"{request.target_seconds:g}",
                    "--max-parts",
                    str(request.max_parts),
                ]
            if request.plan_only:
                argv.append("--plan-only")
            if request.overwrite:
                argv.append("--force")
            if self._recursive:
                argv.append("--recursive")

            stage = "rendering" if request.from_plan is not None else "planning"
            job = Job(id=uuid.uuid4().hex[:8], kind="film", stage=stage)
            self._begin(job, film=request)
            self._spawn(argv, self._on_film_line, self._finish_film)
            return job.to_dict()

    def start_clips(self, request: ClipExportRequestData) -> dict[str, Any]:
        plan_path = self._output_dir / request.plan_name
        try:
            clips = plan_clips(read_plan(plan_path))
        except PlanFileError as exc:
            raise RequestError("plan_name", str(exc)) from exc
        existing = existing_outputs(clips, request.folder)
        if existing and not request.overwrite:
            raise ExistsError(existing)

        argv = [
            sys.executable,
            "-m",
            "scanner.film.clips_cli",
            "--plan",
            str(plan_path),
            "--output-dir",
            str(request.folder),
            "--folder",
            str(self._folder),
        ]
        if request.overwrite:
            argv.append("--force")
        with self._lock:
            self._ensure_idle()
            job = Job(id=uuid.uuid4().hex[:8], kind="clips", stage="cutting")
            job.progress = {"done": 0, "total": len(clips)}
            self._begin(job, clips=clips, clip_folder=request.folder)
            self._spawn(argv, self._on_clips_line, self._finish_clips)
            return job.to_dict()

    # -- control -----------------------------------------------------------

    def cancel(self) -> dict[str, Any]:
        with self._lock:
            if (
                self._job is None
                or self._job.state != JOB_RUNNING
                or self._process is None
            ):
                raise NoJobRunningError("No job is running")
            self._cancel_requested = True
            process, thread = self._process, self._thread
        process.interrupt()
        self._join(thread, self._grace)
        if thread is not None and thread.is_alive():
            logger.warning("Job did not stop after interrupt; terminating")
            process.terminate()
            self._join(thread, _ESCALATION_WAIT_S)
        if thread is not None and thread.is_alive():
            process.kill()
            self._join(thread, _ESCALATION_WAIT_S)
        return self.current() or {}

    def shutdown(self) -> None:
        """Stop a running child (used when the server exits)."""
        try:
            self.cancel()
        except NoJobRunningError:
            pass

    @staticmethod
    def _join(thread: threading.Thread | None, timeout: float) -> None:
        if thread is not None:
            thread.join(timeout)

    # -- internals ---------------------------------------------------------

    def _ensure_idle(self) -> None:
        if self._job is not None and self._job.state == JOB_RUNNING:
            raise JobBusyError(self._job.to_dict())

    def _begin(
        self,
        job: Job,
        targets: list[VideoEntry] | None = None,
        film: FilmRequestData | None = None,
        clips: list[Clip] | None = None,
        clip_folder: Path | None = None,
    ) -> None:
        self._job = job
        self._cancel_requested = False
        self._targets = targets or []
        self._film = film
        self._clips = clips or []
        self._clip_folder = clip_folder
        self._last_error = ""
        self._last_summary = ""
        self._failure_buffer = []
        self._failure_index = None

    def _write_scenario(self, scenario: str) -> Path:
        directory = Path(tempfile.mkdtemp(prefix="vl_web_"))
        self._temp_dirs.append(directory)
        path = directory / "scenario.txt"
        path.write_text(scenario, encoding="utf-8")
        return path

    def _spawn(
        self,
        argv: list[str],
        on_line: Callable[[str], None],
        finish: Callable[[int], None],
    ) -> None:
        job = self._job
        assert job is not None
        logger.info("Job %s (%s) started", job.id, job.kind)
        try:
            process = self._launcher(argv, _child_env())
        except OSError as exc:
            job.state = JOB_FAILED
            job.message = f"Could not start the command: {exc}"
            job.finished_at = _now()
            self._cleanup_temp()
            return
        self._process = process
        self._thread = threading.Thread(
            target=self._run,
            args=(process, on_line, finish),
            name=f"job-{job.id}",
            daemon=True,
        )
        self._thread.start()

    def _run(
        self,
        process: ChildProcess,
        on_line: Callable[[str], None],
        finish: Callable[[int], None],
    ) -> None:
        job = self._job
        assert job is not None
        code = -1
        try:
            for raw in process.stdout or ():
                with self._lock:
                    on_line(raw.rstrip("\n"))
            code = process.wait()
        except Exception:
            logger.exception("Job %s reader failed", job.id)
        finally:
            with self._lock:
                self._finalize(job, code, finish)
            self._cleanup_temp()
            logger.info("Job %s ended: %s", job.id, job.state)

    def _finalize(self, job: Job, code: int, finish: Callable[[int], None]) -> None:
        finish(code)
        if self._cancel_requested:
            job.state = JOB_CANCELLED
            job.message = "Cancelled."
        elif code == _EXIT_USAGE_LIMIT:
            job.state = JOB_USAGE_LIMIT
            job.message = (
                self._last_summary or "Claude usage limit reached. Try again later."
            )
        elif code == 0:
            job.state = JOB_SUCCEEDED
            job.message = self._last_summary or "Finished."
        else:
            job.state = JOB_FAILED
            job.message = (
                self._last_error
                or self._last_summary
                or f"Command exited with status {code}."
            )
            written = sum(1 for c in self._clips if c.state == CLIP_DONE)
            if job.kind == "clips" and written:
                job.state = JOB_INCOMPLETE
                job.message = (
                    f"{written} of {len(self._clips)} clips written; "
                    "the list shows which ones failed."
                )
        job.stage = "done"
        job.finished_at = _now()

    def _cleanup_temp(self) -> None:
        with self._lock:
            directories, self._temp_dirs = self._temp_dirs, []
        for directory in directories:
            shutil.rmtree(directory, ignore_errors=True)

    # -- analyze job -------------------------------------------------------

    def _video_for_path(self, path: str) -> int | None:
        for index, target in enumerate(self._targets):
            if str(target.path) == path:
                return index
        return None

    def _settle(self, index: int) -> None:
        """Decide a started video's outcome from the sidecar on disk."""
        assert self._job is not None
        video = self._job.videos[index]
        if sidecar_path(self._targets[index].path).exists():
            video["state"], video["error"] = "analyzed", None
        else:
            video["state"] = "failed"
            video["error"] = video["error"] or "No description was written."
        self._update_progress()

    def _update_progress(self) -> None:
        assert self._job is not None and self._job.progress is not None
        finished = sum(
            1 for v in self._job.videos if v["state"] in ("analyzed", "failed")
        )
        self._job.progress["done"] = finished

    def _on_analyze_line(self, line: str) -> None:
        assert self._job is not None
        text = _strip_prefix(
            line.split(": ", 1)[1] if line.startswith("INFO: ") else line
        )
        if line.startswith("ERROR: "):
            self._last_error = text
        if text.startswith(("Done.", "Stopped:")):
            self._last_summary = (
                text if text.startswith("Stopped:") else self._last_summary or text
            )

        match = _PROCESSING.search(text) if line.startswith("INFO: ") else None
        if match is not None:
            self._close_failure_buffer()
            for index, video in enumerate(self._job.videos):
                if video["state"] == "analyzing":
                    self._settle(index)
            started = self._video_for_path(match.group(1))
            if started is not None:
                self._job.videos[started]["state"] = "analyzing"
            return
        failed = _FAILED.search(text) if line.startswith("ERROR: ") else None
        if failed is not None:
            self._close_failure_buffer()
            self._failure_index = self._video_for_path(failed.group(1))
            self._failure_buffer = []
            return
        if (
            self._failure_index is not None
            and line.strip()
            and not line.startswith("INFO: ")
        ):
            self._failure_buffer.append(line.strip())

    def _close_failure_buffer(self) -> None:
        if self._failure_index is not None and self._job is not None:
            reason = (
                self._failure_buffer[-1] if self._failure_buffer else "Analysis failed."
            )
            self._job.videos[self._failure_index]["error"] = reason[
                :_FAILURE_REASON_CHARS
            ]
        self._failure_index = None
        self._failure_buffer = []

    def _finish_analyze(self, code: int) -> None:
        assert self._job is not None
        self._close_failure_buffer()
        stopped_early = self._cancel_requested or code == _EXIT_USAGE_LIMIT
        for index, video in enumerate(self._job.videos):
            exists = sidecar_path(self._targets[index].path).exists()
            if video["state"] == "analyzing" and not exists and stopped_early:
                video["state"] = "not_analyzed"  # interrupted, not failed
            elif video["state"] in ("analyzing", "failed") or exists:
                self._settle(index)
            elif stopped_early or code != 0:
                video["state"] = "not_analyzed"
            else:
                video["state"] = "failed"
                video["error"] = "Not processed."
        self._update_progress()
        failures = sum(1 for v in self._job.videos if v["state"] == "failed")
        if failures and code == 1:
            self._last_error = f"{failures} video(s) failed; the rows show the reasons."

    # -- film job ----------------------------------------------------------

    def _on_film_line(self, line: str) -> None:
        assert self._job is not None and self._film is not None
        if line.startswith("ERROR: "):
            self._last_error = _strip_prefix(line)
        elif line.startswith("Plan saved:") and not self._film.plan_only:
            self._job.stage = "rendering"
        elif line.startswith("Parts:"):
            self._last_summary = line

    def _finish_film(self, code: int) -> None:
        assert self._job is not None and self._film is not None
        if code != 0 or self._cancel_requested:
            return
        request = self._film
        plan_name = request.from_plan or f"{Path(request.name).stem}.plan.json"
        parts = 0
        length = 0.0
        try:
            plan = read_plan_json(self._output_dir, plan_name)
        except ValueError:
            plan = None
        if isinstance(plan, dict):
            for part in plan.get("parts", []):
                parts += 1
                length += float(part["end"]) - float(part["start"])
        self._job.result = {
            "plan_name": plan_name,
            "film_name": None if request.plan_only else request.name,
            "parts": parts,
            "length_seconds": round(length, 1),
        }

    # -- clips job ---------------------------------------------------------

    def _clip_by_number(self, number: int) -> Clip | None:
        return self._clips[number - 1] if 1 <= number <= len(self._clips) else None

    def _update_clip_progress(self) -> None:
        assert self._job is not None and self._job.progress is not None
        self._job.progress["done"] = sum(
            1 for c in self._clips if c.state in (CLIP_DONE, CLIP_FAILED)
        )

    def _on_clips_line(self, line: str) -> None:
        started = _CLIP_START.match(line)
        if started is not None:
            clip = self._clip_by_number(int(started.group(1)))
            if clip is not None:
                clip.state = CLIP_CUTTING
            return
        if line.startswith("Written: "):
            name = line.removeprefix("Written: ")
            for clip in self._clips:
                if clip.name == name:
                    clip.state = CLIP_DONE
            self._update_clip_progress()
            return
        if line.startswith("ERROR: "):
            text = _strip_prefix(line)
            failed = _CLIP_FAILED.match(text)
            clip = self._clip_by_number(int(failed.group(1))) if failed else None
            if failed is not None and clip is not None:
                clip.state, clip.error = (
                    CLIP_FAILED,
                    failed.group(3)[:_FAILURE_REASON_CHARS],
                )
                self._update_clip_progress()
            else:
                self._last_error = text
        elif line.startswith("Clips:"):
            self._last_summary = line

    def _finish_clips(self, code: int) -> None:
        assert self._job is not None and self._clip_folder is not None
        for clip in self._clips:
            if clip.state == CLIP_CUTTING:
                clip.state = CLIP_WAITING  # interrupted, not finished
        self._update_clip_progress()
        written = [c for c in self._clips if c.state == CLIP_DONE]
        self._job.result = {
            "folder": str(self._clip_folder),
            "clips": [
                {
                    "number": c.number,
                    "name": c.name,
                    "source": c.source.name,
                    "start": round(c.start, 3),
                    "end": round(c.end, 3),
                    "length": round(c.length, 3),
                    "reason": c.reason,
                    "state": c.state,
                    "error": c.error,
                }
                for c in self._clips
            ],
            "total_seconds": round(sum(c.length for c in written), 1),
            "incomplete": 0 < len(written) < len(self._clips),
        }

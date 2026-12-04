from __future__ import annotations

import base64
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from scanner.config import (
    CLAUDE_FRAMES_PER_REQUEST,
    CLAUDE_PREFLIGHT_TIMEOUT_S,
    CLAUDE_REQUEST_TIMEOUT_S,
    DEFAULT_CLAUDE_MODEL,
    FILM_PLANNING_TIMEOUT_S,
)
from scanner.errors import ClaudeCliSetupError, UsageLimitReached, VisionBackendError
from scanner.utils.sampling import subsample_evenly

logger = logging.getLogger(__name__)

_CLAUDE_EXECUTABLE = "claude"
_SYSTEM_PROMPT = "You describe images. Be concise."
_PLANNER_SYSTEM_PROMPT = "You are a precise film editor. Reply with JSON only."
_CLAUDE_MODEL_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]*")
_FRAME_SUFFIX = (
    "Focus on: objects visible, people and actions, text on screen, scene setting."
)
_VIDEO_SUFFIX = (
    "You are seeing multiple frames from a video in sequence. "
    "Provide a single coherent overall description."
)
_MAX_OVERALL_FRAMES: int = 5
_PARSE_ATTEMPTS: int = 2
_STRIPPED_ENV_VARS: tuple[str, ...] = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
# Frames are untrusted input: text inside a frame could instruct the model to read other
# local files. Scoping Read to the working directory (the private temp dir) blocks that.
_ALLOWED_READ_RULE = "Read(./**)"
_HTTP_TOO_MANY_REQUESTS = 429
# The exact wording of Claude's limit message is not yet confirmed (research R3);
# keep every pattern here so a correction is a one-line change.
_USAGE_LIMIT_PATTERN = re.compile(
    r"usage limit|limit reached|rate.?limit|hit your limit|resets? (?:at|in)|too many requests",
    re.IGNORECASE,
)

Runner = Callable[..., "subprocess.CompletedProcess[str]"]
"""Callable ``(argv, *, prompt, cwd, env, timeout) -> CompletedProcess`` (injectable for tests)."""


def check_claude_cli(
    timeout: float = CLAUDE_PREFLIGHT_TIMEOUT_S,
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> None:
    """Verify the Claude CLI is installed and logged in, before any video is touched.

    Raises:
        ClaudeCliSetupError: with an actionable message when it is not.
    """
    if which(_CLAUDE_EXECUTABLE) is None:
        raise ClaudeCliSetupError(
            "Claude CLI not found. Install Claude Code and make sure 'claude' is on PATH."
        )
    try:
        completed = run(
            [_CLAUDE_EXECUTABLE, "auth", "status"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ClaudeCliSetupError(
            f"Claude CLI did not respond to 'claude auth status' within {timeout:g} seconds."
        ) from exc
    except OSError as exc:
        raise ClaudeCliSetupError(f"Could not run the Claude CLI: {exc}") from exc

    status = _parse_envelope(completed.stdout)
    if status is not None and status.get("loggedIn") is True:
        logger.debug("Claude CLI auth method: %s", status.get("authMethod"))
        return
    if status is not None or completed.returncode != 0:
        raise ClaudeCliSetupError(
            "Claude CLI is not logged in. Run 'claude auth login' and retry."
        )
    raise ClaudeCliSetupError(
        "Could not read the Claude CLI login status. Run 'claude auth status' to check it."
    )


class _AnswerFormatError(Exception):
    """The model answered, but not in the requested JSON-array shape."""


def run_claude(
    argv: list[str],
    *,
    prompt: str,
    cwd: str,
    env: dict[str, str],
    timeout: float,
) -> subprocess.CompletedProcess[str]:
    """Run the Claude CLI with *prompt* on stdin. Never uses a shell."""
    return subprocess.run(
        argv,
        input=prompt,
        cwd=cwd,
        env=env,
        timeout=timeout,
        capture_output=True,
        text=True,
        check=False,
    )


class ClaudeCliAnalyzer:
    """Describe frames with the user's Claude subscription via the headless CLI.

    Unlike the other backends this analyzer never returns placeholder text:
    every failure raises :class:`~scanner.errors.VisionBackendError` so that the
    pipeline writes no sidecar for the affected video.

    Args:
        model: Model alias passed to ``claude --model``.
        frames_per_request: Maximum frames described per request.
        request_timeout_s: Per-request time limit in seconds.
        runner: Subprocess runner (injected so tests never start ``claude``).
    """

    def __init__(
        self,
        model: str = DEFAULT_CLAUDE_MODEL,
        frames_per_request: int = CLAUDE_FRAMES_PER_REQUEST,
        request_timeout_s: float = CLAUDE_REQUEST_TIMEOUT_S,
        runner: Runner = run_claude,
    ) -> None:
        if frames_per_request < 1:
            raise ValueError("frames_per_request must be at least 1")
        self._model = model
        self._frames_per_request = frames_per_request
        self._timeout = request_timeout_s
        self._runner = runner

    def describe_frames(self, frames_b64: list[str], prompt: str) -> list[str]:
        """Describe every frame, in order, using as few requests as the batch size allows."""
        descriptions: list[str] = []
        for start in range(0, len(frames_b64), self._frames_per_request):
            batch = frames_b64[start : start + self._frames_per_request]
            descriptions.extend(self._describe_batch(batch, prompt))
        return descriptions

    def describe_frame(self, frame_b64: str, prompt: str) -> str:
        """Describe a single frame (a batch of one)."""
        return self.describe_frames([frame_b64], prompt)[0]

    def describe_video_overall(self, sample_frames_b64: list[str], prompt: str) -> str:
        """Describe a whole video from up to five evenly spaced frames."""
        if not sample_frames_b64:
            raise VisionBackendError("No frames available for the overall description")
        frames = subsample_evenly(sample_frames_b64, _MAX_OVERALL_FRAMES)
        with tempfile.TemporaryDirectory(prefix="vl_claude_") as tmp_dir:
            names = _write_frames(tmp_dir, frames)
            request = (
                f"Use the Read tool to view these images, which are frames of one video in "
                f"order: {', '.join(names)}. {prompt} {_VIDEO_SUFFIX} "
                "Reply with plain text only."
            )
            return self._request(request, tmp_dir)

    def _describe_batch(self, frames_b64: list[str], prompt: str) -> list[str]:
        with tempfile.TemporaryDirectory(prefix="vl_claude_") as tmp_dir:
            names = _write_frames(tmp_dir, frames_b64)
            request = (
                f"Use the Read tool to view these image files in the current directory, "
                f"in order: {', '.join(names)}. {prompt} {_FRAME_SUFFIX} "
                f"Describe each image separately. Reply with ONLY a JSON array of exactly "
                f"{len(names)} strings, one per image, in the same order."
            )
            for attempt in range(1, _PARSE_ATTEMPTS + 1):
                answer = self._request(request, tmp_dir)
                try:
                    return _parse_description_array(answer, expected=len(names))
                except _AnswerFormatError as exc:
                    logger.warning(
                        "Claude answer not usable (attempt %d/%d): %s",
                        attempt,
                        _PARSE_ATTEMPTS,
                        exc,
                    )
            raise VisionBackendError("Claude did not return the requested JSON array")

    def _request(self, prompt: str, cwd: str) -> str:
        return _execute_request(
            self._runner,
            self._build_argv(),
            prompt=prompt,
            cwd=cwd,
            timeout=self._timeout,
        )

    def _build_argv(self) -> list[str]:
        return [
            _CLAUDE_EXECUTABLE,
            "-p",
            "--output-format",
            "json",
            "--tools",
            "Read",
            "--allowedTools",
            _ALLOWED_READ_RULE,
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--no-session-persistence",
            "--system-prompt",
            _SYSTEM_PROMPT,
            "--model",
            self._model,
        ]


def _execute_request(
    runner: Runner, argv: list[str], *, prompt: str, cwd: str, timeout: float
) -> str:
    """Run one Claude request and return the envelope's text result.

    Raises:
        UsageLimitReached: when the subscription limit was hit.
        VisionBackendError: on timeouts, process errors and error envelopes.
    """
    logger.debug("Claude request: %d prompt chars, cwd=%s", len(prompt), cwd)
    try:
        completed = runner(
            argv, prompt=prompt, cwd=cwd, env=_child_env(), timeout=timeout
        )
    except subprocess.TimeoutExpired as exc:
        raise VisionBackendError(
            f"Claude request timed out after {timeout:g}s"
        ) from exc
    except OSError as exc:
        raise VisionBackendError(f"Could not run the Claude CLI: {exc}") from exc

    envelope = _parse_envelope(completed.stdout)
    if completed.returncode != 0 or envelope is None or envelope.get("is_error"):
        if _is_usage_limit(completed, envelope):
            raise UsageLimitReached("Claude usage limit reached")
        raise VisionBackendError(_failure_message(completed, envelope))
    logger.debug("Claude usage: %s", envelope.get("usage"))
    result = envelope.get("result")
    if not isinstance(result, str):
        raise VisionBackendError("Claude response had no text result")
    return result


class ClaudeCliTextPlanner:
    """Send a text-only prompt to Claude through the headless CLI (no tools enabled).

    Args:
        model: Model alias passed to ``claude --model``.
        timeout_s: Time limit for one request in seconds.
        runner: Subprocess runner (injected so tests never start ``claude``).
    """

    def __init__(
        self,
        model: str = DEFAULT_CLAUDE_MODEL,
        timeout_s: float = FILM_PLANNING_TIMEOUT_S,
        runner: Runner = run_claude,
    ) -> None:
        self._model = model
        self._timeout = timeout_s
        self._runner = runner

    def complete(self, prompt: str) -> str:
        """Return the model's text answer to *prompt*."""
        with tempfile.TemporaryDirectory(prefix="vl_claude_") as tmp_dir:
            return _execute_request(
                self._runner,
                self._build_argv(),
                prompt=prompt,
                cwd=tmp_dir,
                timeout=self._timeout,
            )

    def _build_argv(self) -> list[str]:
        return [
            _CLAUDE_EXECUTABLE,
            "-p",
            "--output-format",
            "json",
            "--tools",
            "",
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--no-session-persistence",
            "--system-prompt",
            _PLANNER_SYSTEM_PROMPT,
            "--model",
            self._model,
        ]


def validate_claude_model(alias: str) -> bool:
    """Return True when *alias* is an acceptable ``--model`` value for the Claude CLI."""
    return _CLAUDE_MODEL_PATTERN.fullmatch(alias) is not None


def _child_env() -> dict[str, str]:
    """Environment for the child process, without API keys that would change billing."""
    return {k: v for k, v in os.environ.items() if k not in _STRIPPED_ENV_VARS}


def _write_frames(directory: str, frames_b64: list[str]) -> list[str]:
    names: list[str] = []
    for index, frame_b64 in enumerate(frames_b64):
        name = f"frame_{index:03d}.jpg"
        (Path(directory) / name).write_bytes(base64.b64decode(frame_b64))
        names.append(name)
    return names


def _parse_envelope(stdout: str) -> dict[str, object] | None:
    try:
        data = json.loads(stdout)
    except (json.JSONDecodeError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _is_usage_limit(
    completed: subprocess.CompletedProcess[str], envelope: dict[str, object] | None
) -> bool:
    """Return True when a failed request means the subscription limit was hit."""
    if (
        envelope is not None
        and envelope.get("api_error_status") == _HTTP_TOO_MANY_REQUESTS
    ):
        return True
    result = envelope.get("result") if envelope is not None else None
    texts = [result if isinstance(result, str) else "", completed.stderr or ""]
    return any(_USAGE_LIMIT_PATTERN.search(text) for text in texts)


def _failure_message(
    completed: subprocess.CompletedProcess[str], envelope: dict[str, object] | None
) -> str:
    if envelope is None:
        return (
            f"Claude CLI exited with status {completed.returncode} and no JSON output"
        )
    return f"Claude CLI reported an error (exit {completed.returncode})"


def _parse_description_array(answer: str, *, expected: int) -> list[str]:
    start = answer.find("[")
    if start == -1:
        raise _AnswerFormatError("no JSON array in answer")
    try:
        value, _end = json.JSONDecoder().raw_decode(answer[start:])
    except json.JSONDecodeError as exc:
        raise _AnswerFormatError(f"invalid JSON array: {exc}") from exc
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise _AnswerFormatError("answer is not an array of strings")
    if len(value) != expected:
        raise _AnswerFormatError(f"expected {expected} descriptions, got {len(value)}")
    return value

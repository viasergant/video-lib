from __future__ import annotations


class VisionBackendError(Exception):
    """A single vision request failed (timeout, bad exit, malformed answer).

    The affected video is counted as failed and no sidecar is written for it.
    """


class UsageLimitReached(VisionBackendError):
    """The vision backend reported that its usage limit has been reached.

    The whole batch must stop: no sidecar is written for the current video or
    any later one, so a later re-run resumes where this run stopped.
    """


class ClaudeCliSetupError(Exception):
    """The Claude CLI is missing or not logged in.

    The message states which condition failed and how to fix it.
    """


class PlanningError(Exception):
    """No usable edit plan could be produced (after the one allowed retry)."""


class RenderError(Exception):
    """ffmpeg is unusable, failed, timed out, or produced a film of the wrong length."""


class PlanFileError(Exception):
    """A plan file is unreadable, has an unsupported version, or contains a refused part.

    The message names the faulty entry so the user can fix the file.
    """

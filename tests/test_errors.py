from __future__ import annotations

import pytest

from scanner.errors import ClaudeCliSetupError, UsageLimitReached, VisionBackendError


def test_usage_limit_is_a_vision_backend_error():
    assert issubclass(UsageLimitReached, VisionBackendError)


def test_setup_error_is_not_a_vision_backend_error():
    assert not issubclass(ClaudeCliSetupError, VisionBackendError)


@pytest.mark.parametrize(
    "cls", [VisionBackendError, UsageLimitReached, ClaudeCliSetupError]
)
def test_message_round_trips(cls):
    assert str(cls("something went wrong")) == "something went wrong"


def test_usage_limit_caught_by_backend_error_handler():
    with pytest.raises(VisionBackendError):
        raise UsageLimitReached("limit")


@pytest.mark.parametrize("cls", ["PlanningError", "RenderError", "PlanFileError"])
def test_film_errors_are_plain_exceptions_with_messages(cls):
    from scanner import errors

    error_cls = getattr(errors, cls)
    assert issubclass(error_cls, Exception)
    assert not issubclass(error_cls, VisionBackendError)
    assert str(error_cls("bad part 3")) == "bad part 3"

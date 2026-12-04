from __future__ import annotations

import base64
import json
import os
import subprocess
from pathlib import Path

import pytest

from scanner.analysis.claude_cli import ClaudeCliAnalyzer, check_claude_cli
from scanner.errors import ClaudeCliSetupError, UsageLimitReached, VisionBackendError

_JPEG = base64.b64encode(b"\xff\xd8fakejpeg").decode()


def _envelope(result: str, *, is_error: bool = False, **extra: object) -> str:
    return json.dumps({"result": result, "is_error": is_error, **extra})


def _ok(result: str) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=[], returncode=0, stdout=_envelope(result), stderr=""
    )


class FakeRunner:
    """Records every call and returns queued results (or raises queued exceptions)."""

    def __init__(self, *responses: object) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def __call__(
        self,
        argv: list[str],
        *,
        prompt: str,
        cwd: str,
        env: dict[str, str],
        timeout: float,
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append(
            {
                "argv": argv,
                "prompt": prompt,
                "cwd": cwd,
                "env": env,
                "timeout": timeout,
                "files": sorted(os.listdir(cwd)),
            }
        )
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        assert isinstance(response, subprocess.CompletedProcess)
        return response


def _analyzer(runner: FakeRunner, **kwargs: object) -> ClaudeCliAnalyzer:
    return ClaudeCliAnalyzer(model="sonnet", runner=runner, **kwargs)  # type: ignore[arg-type]


class TestInvocation:
    def test_argv_matches_contract(self):
        runner = FakeRunner(_ok('["one"]'))
        _analyzer(runner).describe_frames([_JPEG], "Describe.")
        argv = runner.calls[0]["argv"]
        assert argv[:3] == ["claude", "-p", "--output-format"]
        assert argv[3] == "json"
        assert "--tools" in argv and argv[argv.index("--tools") + 1] == "Read"
        assert argv[argv.index("--allowedTools") + 1] == "Read(./**)"
        assert argv[argv.index("--setting-sources") + 1] == ""
        for flag in (
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--no-session-persistence",
        ):
            assert flag in argv
        assert "--system-prompt" in argv
        assert argv[argv.index("--model") + 1] == "sonnet"

    def test_read_permission_is_confined_to_the_working_directory(self):
        """Frames are untrusted: Read must not be a blanket allow (verified in the spike)."""
        runner = FakeRunner(_ok('["a"]'))
        _analyzer(runner).describe_frames([_JPEG], "p")
        argv = runner.calls[0]["argv"]
        assert argv[argv.index("--allowedTools") + 1] != "Read"
        assert argv[argv.index("--allowedTools") + 1].startswith("Read(./")

    def test_prompt_is_sent_on_stdin_and_names_the_frames(self):
        runner = FakeRunner(_ok('["a", "b"]'))
        _analyzer(runner).describe_frames([_JPEG, _JPEG], "Describe.")
        prompt = runner.calls[0]["prompt"]
        assert "frame_000.jpg" in prompt and "frame_001.jpg" in prompt
        assert "Describe." in prompt
        assert prompt not in runner.calls[0]["argv"]

    def test_frames_are_written_to_the_working_directory(self):
        runner = FakeRunner(_ok('["a", "b"]'))
        _analyzer(runner).describe_frames([_JPEG, _JPEG], "p")
        assert runner.calls[0]["files"] == ["frame_000.jpg", "frame_001.jpg"]

    def test_working_directory_is_private(self):
        modes: list[int] = []

        def runner(argv, *, prompt, cwd, env, timeout):
            modes.append(os.stat(cwd).st_mode & 0o777)
            return _ok('["a"]')

        _analyzer(runner).describe_frames([_JPEG], "p")  # type: ignore[arg-type]
        assert modes == [0o700]

    def test_api_key_variables_are_removed_from_child_env(self, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
        monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "secret2")
        monkeypatch.setenv("KEEP_ME", "1")
        runner = FakeRunner(_ok('["a"]'))
        _analyzer(runner).describe_frames([_JPEG], "p")
        env = runner.calls[0]["env"]
        assert "ANTHROPIC_API_KEY" not in env
        assert "ANTHROPIC_AUTH_TOKEN" not in env
        assert env["KEEP_ME"] == "1"

    def test_request_timeout_is_passed_to_the_runner(self):
        runner = FakeRunner(_ok('["a"]'))
        _analyzer(runner, request_timeout_s=42.0).describe_frames([_JPEG], "p")
        assert runner.calls[0]["timeout"] == 42.0


class TestParsing:
    def test_descriptions_returned_in_order(self):
        runner = FakeRunner(_ok('["first", "second", "third"]'))
        result = _analyzer(runner).describe_frames([_JPEG] * 3, "p")
        assert result == ["first", "second", "third"]

    def test_code_fenced_array_is_accepted(self):
        runner = FakeRunner(_ok('```json\n["x", "y"]\n```'))
        assert _analyzer(runner).describe_frames([_JPEG] * 2, "p") == ["x", "y"]

    def test_array_surrounded_by_prose_is_accepted(self):
        runner = FakeRunner(_ok('Here you go: ["x"] hope that helps'))
        assert _analyzer(runner).describe_frames([_JPEG], "p") == ["x"]


class TestBatchingAndOverall:
    def test_frames_split_into_requests_of_at_most_batch_size(self):
        runner = FakeRunner(_ok('["a","b"]'), _ok('["c","d"]'), _ok('["e"]'))
        result = _analyzer(runner, frames_per_request=2).describe_frames(
            [_JPEG] * 5, "p"
        )
        assert result == ["a", "b", "c", "d", "e"]
        assert [len(c["files"]) for c in runner.calls] == [2, 2, 1]

    def test_empty_input_makes_no_request(self):
        runner = FakeRunner()
        assert _analyzer(runner).describe_frames([], "p") == []
        assert runner.calls == []

    def test_describe_frame_delegates_to_describe_frames(self):
        runner = FakeRunner(_ok('["single"]'))
        assert _analyzer(runner).describe_frame(_JPEG, "p") == "single"
        assert len(runner.calls) == 1

    def test_overall_returns_plain_text_from_one_request(self):
        runner = FakeRunner(_ok("A boy walks along a river."))
        text = _analyzer(runner).describe_video_overall([_JPEG] * 3, "p")
        assert text == "A boy walks along a river."
        assert len(runner.calls) == 1

    def test_overall_sends_at_most_five_frames(self):
        runner = FakeRunner(_ok("overall"))
        _analyzer(runner).describe_video_overall([_JPEG] * 12, "p")
        assert len(runner.calls[0]["files"]) == 5

    def test_overall_with_no_frames_fails_instead_of_returning_placeholder(self):
        runner = FakeRunner()
        with pytest.raises(VisionBackendError):
            _analyzer(runner).describe_video_overall([], "p")
        assert runner.calls == []

    def test_twenty_frames_take_at_most_five_requests_at_defaults(self):
        runner = FakeRunner(*[_ok('["a","b","c","d","e"]')] * 4, _ok("overall"))
        analyzer = ClaudeCliAnalyzer(model="sonnet", runner=runner)
        analyzer.describe_frames([_JPEG] * 20, "p")
        analyzer.describe_video_overall([_JPEG] * 20, "p")
        assert len(runner.calls) <= 5


class TestTempFiles:
    def test_working_directory_removed_after_success(self):
        runner = FakeRunner(_ok('["a"]'))
        _analyzer(runner).describe_frames([_JPEG], "p")
        assert not Path(runner.calls[0]["cwd"]).exists()


def _failed(stdout: str = "", stderr: str = "", returncode: int = 1):
    return subprocess.CompletedProcess(
        args=[], returncode=returncode, stdout=stdout, stderr=stderr
    )


class TestUsageLimitDetection:
    @pytest.mark.parametrize(
        "completed",
        [
            _failed(stdout=_envelope("anything", is_error=True, api_error_status=429)),
            _failed(
                stdout=_envelope(
                    "Claude AI usage limit reached|1760000000", is_error=True
                )
            ),
            _failed(
                stdout=_envelope("You've hit your limit - resets at 3pm", is_error=True)
            ),
            _failed(
                stdout=_envelope("Rate limit exceeded", is_error=True), returncode=0
            ),
            _failed(
                stdout="not json", stderr="Error: usage limit reached, resets in 2h"
            ),
        ],
    )
    def test_usage_limit_raises_usage_limit_reached_without_retry(self, completed):
        runner = FakeRunner(completed)
        with pytest.raises(UsageLimitReached):
            _analyzer(runner).describe_frames([_JPEG], "p")
        assert len(runner.calls) == 1

    def test_usage_limit_on_overall_description_also_raises(self):
        runner = FakeRunner(
            _failed(stdout=_envelope("usage limit reached", is_error=True))
        )
        with pytest.raises(UsageLimitReached):
            _analyzer(runner).describe_video_overall([_JPEG], "p")

    def test_usage_limit_in_a_later_batch_discards_earlier_results(self):
        runner = FakeRunner(
            _ok('["a","b"]'),
            _failed(stdout=_envelope("usage limit reached", is_error=True)),
        )
        with pytest.raises(UsageLimitReached):
            _analyzer(runner, frames_per_request=2).describe_frames([_JPEG] * 4, "p")

    def test_other_errors_are_backend_errors_but_not_usage_limit(self):
        runner = FakeRunner(_failed(stdout=_envelope("something broke", is_error=True)))
        with pytest.raises(VisionBackendError) as excinfo:
            _analyzer(runner).describe_frames([_JPEG], "p")
        assert not isinstance(excinfo.value, UsageLimitReached)

    def test_non_json_output_with_failure_exit_is_backend_error(self):
        runner = FakeRunner(_failed(stdout="garbage", stderr="boom"))
        with pytest.raises(VisionBackendError):
            _analyzer(runner).describe_frames([_JPEG], "p")


class TestMalformedAnswers:
    def test_malformed_then_valid_answer_succeeds_on_retry(self):
        runner = FakeRunner(_ok("sorry, no array"), _ok('["fine"]'))
        assert _analyzer(runner).describe_frames([_JPEG], "p") == ["fine"]
        assert len(runner.calls) == 2

    def test_wrong_count_is_retried_then_fails(self):
        runner = FakeRunner(_ok('["only one"]'), _ok('["only one"]'))
        with pytest.raises(VisionBackendError):
            _analyzer(runner).describe_frames([_JPEG] * 2, "p")
        assert len(runner.calls) == 2

    def test_never_returns_placeholder_text(self):
        runner = FakeRunner(_ok("nope"), _ok("still nope"))
        with pytest.raises(VisionBackendError):
            _analyzer(runner).describe_frames([_JPEG], "p")

    @pytest.mark.parametrize("answer", ["[1, 2]", '{"a": 1}', "[unterminated"])
    def test_non_string_or_invalid_arrays_are_rejected(self, answer):
        runner = FakeRunner(_ok(answer), _ok(answer))
        with pytest.raises(VisionBackendError):
            _analyzer(runner).describe_frames([_JPEG] * 2, "p")


class TestTempFilesRemovedOnFailure:
    @staticmethod
    def _capturing_runner(raise_with):
        seen: list[str] = []

        def runner(argv, *, prompt, cwd, env, timeout):
            seen.append(cwd)
            if isinstance(raise_with, BaseException):
                raise raise_with
            return raise_with

        return runner, seen

    def test_removed_after_backend_error(self):
        runner, seen = self._capturing_runner(
            _failed(stdout=_envelope("bad", is_error=True))
        )
        with pytest.raises(VisionBackendError):
            _analyzer(runner).describe_frames([_JPEG], "p")
        assert not Path(seen[0]).exists()

    def test_removed_after_usage_limit(self):
        runner, seen = self._capturing_runner(
            _failed(stdout=_envelope("usage limit reached", is_error=True))
        )
        with pytest.raises(UsageLimitReached):
            _analyzer(runner).describe_frames([_JPEG], "p")
        assert not Path(seen[0]).exists()

    def test_removed_after_keyboard_interrupt(self):
        runner, seen = self._capturing_runner(KeyboardInterrupt())
        with pytest.raises(KeyboardInterrupt):
            _analyzer(runner).describe_frames([_JPEG], "p")
        assert not Path(seen[0]).exists()


class TestRequestTimeoutAndLaunchErrors:
    def test_timeout_becomes_backend_error_naming_the_limit(self):
        runner = FakeRunner(subprocess.TimeoutExpired(cmd="claude", timeout=7))
        with pytest.raises(VisionBackendError, match="timed out after 7s"):
            _analyzer(runner, request_timeout_s=7).describe_frames([_JPEG], "p")

    def test_timeout_is_not_retried_and_cleans_up(self):
        runner = FakeRunner(subprocess.TimeoutExpired(cmd="claude", timeout=7))
        with pytest.raises(VisionBackendError):
            _analyzer(runner).describe_frames([_JPEG], "p")
        assert len(runner.calls) == 1
        assert not Path(runner.calls[0]["cwd"]).exists()

    def test_missing_executable_becomes_backend_error(self):
        runner = FakeRunner(FileNotFoundError("claude"))
        with pytest.raises(VisionBackendError, match="Could not run the Claude CLI"):
            _analyzer(runner).describe_frames([_JPEG], "p")


def _status(payload: object, returncode: int = 0):
    stdout = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.CompletedProcess(
        args=[], returncode=returncode, stdout=stdout, stderr=""
    )


class TestPreflight:
    def test_passes_when_logged_in(self):
        calls: list[list[str]] = []

        def run(argv, **kwargs):
            calls.append(argv)
            return _status({"loggedIn": True, "authMethod": "claude.ai"})

        check_claude_cli(which=lambda name: "/usr/bin/claude", run=run)
        assert calls == [["claude", "auth", "status"]]

    def test_missing_cli_names_the_fix(self):
        with pytest.raises(
            ClaudeCliSetupError, match="Claude CLI not found"
        ) as excinfo:
            check_claude_cli(which=lambda name: None, run=lambda *a, **k: _status({}))
        assert "PATH" in str(excinfo.value)

    def test_logged_out_names_the_login_command(self):
        with pytest.raises(ClaudeCliSetupError, match="not logged in") as excinfo:
            check_claude_cli(
                which=lambda name: "/usr/bin/claude",
                run=lambda *a, **k: _status({"loggedIn": False}),
            )
        assert "claude auth login" in str(excinfo.value)

    def test_failure_exit_without_json_is_treated_as_logged_out(self):
        with pytest.raises(ClaudeCliSetupError, match="not logged in"):
            check_claude_cli(
                which=lambda name: "/usr/bin/claude",
                run=lambda *a, **k: _status("Not logged in", returncode=1),
            )

    def test_unparseable_status_output_is_reported(self):
        with pytest.raises(ClaudeCliSetupError, match="login status"):
            check_claude_cli(
                which=lambda name: "/usr/bin/claude",
                run=lambda *a, **k: _status("???", returncode=0),
            )

    def test_status_timeout_is_reported_with_the_limit(self):
        def run(argv, **kwargs):
            raise subprocess.TimeoutExpired(cmd=argv, timeout=kwargs["timeout"])

        with pytest.raises(ClaudeCliSetupError, match="within 5 seconds"):
            check_claude_cli(timeout=5, which=lambda name: "/usr/bin/claude", run=run)

    def test_status_check_uses_the_given_timeout_and_no_shell(self):
        seen: dict[str, object] = {}

        def run(argv, **kwargs):
            seen.update(kwargs)
            return _status({"loggedIn": True})

        check_claude_cli(timeout=3, which=lambda name: "/usr/bin/claude", run=run)
        assert seen["timeout"] == 3
        assert not seen.get("shell")


class TestRemainingBranches:
    def test_preflight_os_error_is_a_setup_error(self):
        def run(argv, **kwargs):
            raise PermissionError("denied")

        with pytest.raises(ClaudeCliSetupError, match="Could not run the Claude CLI"):
            check_claude_cli(which=lambda name: "/usr/bin/claude", run=run)

    def test_batch_size_below_one_is_rejected(self):
        with pytest.raises(ValueError):
            ClaudeCliAnalyzer(frames_per_request=0)

    def test_response_without_text_result_is_a_backend_error(self):
        runner = FakeRunner(
            subprocess.CompletedProcess(
                args=[], returncode=0, stdout=json.dumps({"is_error": False}), stderr=""
            )
        )
        with pytest.raises(VisionBackendError, match="no text result"):
            _analyzer(runner).describe_frames([_JPEG], "p")

    def test_default_runner_uses_a_list_argv_stdin_and_no_shell(self, monkeypatch):
        from scanner.analysis import claude_cli

        captured: dict[str, object] = {}

        def fake_run(argv, **kwargs):
            captured["argv"] = argv
            captured.update(kwargs)
            return subprocess.CompletedProcess(argv, 0, stdout="{}", stderr="")

        monkeypatch.setattr(claude_cli.subprocess, "run", fake_run)
        claude_cli.run_claude(
            ["claude", "-p"], prompt="hi", cwd="/tmp", env={"A": "1"}, timeout=9
        )
        assert captured["argv"] == ["claude", "-p"]
        assert captured["input"] == "hi"
        assert captured["timeout"] == 9
        assert not captured.get("shell")


# ---------------------------------------------------------------------------
# Text-only planner (film command)
# ---------------------------------------------------------------------------


def _planner(runner: FakeRunner, **kwargs: object):
    from scanner.analysis.claude_cli import ClaudeCliTextPlanner

    return ClaudeCliTextPlanner(runner=runner, **kwargs)


class TestClaudeCliTextPlanner:
    def test_argv_disables_tools_and_has_no_read_rule(self):
        runner = FakeRunner(_ok("{}"))
        _planner(runner, model="opus").complete("hi")
        argv = runner.calls[0]["argv"]
        assert argv[argv.index("--tools") + 1] == ""
        assert "--allowedTools" not in argv
        assert not any("Read" in part for part in argv)
        assert argv[argv.index("--model") + 1] == "opus"
        assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv
        assert "--setting-sources" in argv

    def test_prompt_goes_on_stdin_not_argv(self):
        runner = FakeRunner(_ok("{}"))
        _planner(runner).complete("secret scenario")
        assert runner.calls[0]["prompt"] == "secret scenario"
        assert "secret scenario" not in runner.calls[0]["argv"]

    def test_api_keys_removed_from_child_env(self, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
        monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "t")
        runner = FakeRunner(_ok("{}"))
        _planner(runner).complete("p")
        env = runner.calls[0]["env"]
        assert "ANTHROPIC_API_KEY" not in env and "ANTHROPIC_AUTH_TOKEN" not in env

    def test_planning_timeout_is_passed_and_default_is_config(self):
        from scanner.config import FILM_PLANNING_TIMEOUT_S

        runner = FakeRunner(_ok("{}"), _ok("{}"))
        _planner(runner).complete("p")
        _planner(runner, timeout_s=7.5).complete("p")
        assert runner.calls[0]["timeout"] == FILM_PLANNING_TIMEOUT_S
        assert runner.calls[1]["timeout"] == 7.5

    def test_returns_envelope_result(self):
        assert _planner(FakeRunner(_ok("the answer"))).complete("p") == "the answer"

    def test_runs_in_an_empty_temp_dir_that_is_removed(self):
        runner = FakeRunner(_ok("x"))
        _planner(runner).complete("p")
        assert runner.calls[0]["files"] == []
        assert not Path(str(runner.calls[0]["cwd"])).exists()

    def test_usage_limit_raises(self):
        limit = subprocess.CompletedProcess(
            [], 1, _envelope("You have hit your limit", is_error=True), ""
        )
        with pytest.raises(UsageLimitReached):
            _planner(FakeRunner(limit)).complete("p")

    def test_other_failures_raise_backend_error(self):
        for response in (
            subprocess.CompletedProcess([], 1, "", "boom"),
            subprocess.TimeoutExpired("claude", 1),
            FileNotFoundError("claude"),
        ):
            with pytest.raises(VisionBackendError):
                _planner(FakeRunner(response)).complete("p")


@pytest.mark.parametrize(
    "alias", ["sonnet", "opus", "claude-sonnet-5-5", "sonnet[1m]", "a.b:c"]
)
def test_validate_claude_model_accepts(alias):
    from scanner.analysis.claude_cli import validate_claude_model

    assert validate_claude_model(alias)


@pytest.mark.parametrize("alias", ["", "-x", "a b", "a;b", "$(x)", "--model"])
def test_validate_claude_model_rejects(alias):
    from scanner.analysis.claude_cli import validate_claude_model

    assert not validate_claude_model(alias)

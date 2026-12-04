from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from scanner.cli import main


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

def _make_video_files(tmp_path: Path, names: list[str]) -> list[Path]:
    files = []
    for name in names:
        p = tmp_path / name
        p.write_bytes(b"fake-video")
        files.append(p)
    return files


def _base_patches(
    *,
    ollama_list_side_effect=None,
    sidecar_exists_return=False,
    process_side_effect=None,
):
    """Return a dict of patch targets → MagicMock configs."""
    mock_ollama_client = MagicMock()
    if ollama_list_side_effect is not None:
        mock_ollama_client.list.side_effect = ollama_list_side_effect
    else:
        mock_ollama_client.list.return_value = []

    mock_whisper = MagicMock()
    mock_processor = MagicMock()
    if process_side_effect is not None:
        mock_processor.process.side_effect = process_side_effect

    return {
        "ollama_client": mock_ollama_client,
        "whisper": mock_whisper,
        "processor": mock_processor,
        "sidecar_exists_return": sidecar_exists_return,
    }


# ---------------------------------------------------------------------------
# Helper: run CLI with common mocks applied
# ---------------------------------------------------------------------------

def _run(args: list[str], mocks: dict, *, catch_exceptions: bool = False) -> object:
    runner = CliRunner()

    # ollama and faster_whisper are lazily imported inside main(); we patch
    # the modules themselves so the import inside the function body resolves
    # to our mocks.
    import types

    mock_ollama_mod = types.ModuleType("ollama")
    mock_ollama_mod.Client = MagicMock(return_value=mocks["ollama_client"])

    mock_fw_mod = types.ModuleType("faster_whisper")
    mock_fw_mod.WhisperModel = MagicMock(return_value=mocks["whisper"])

    mocks["processor_cls"] = MagicMock(return_value=mocks["processor"])

    with (
        patch.dict("sys.modules", {"ollama": mock_ollama_mod, "faster_whisper": mock_fw_mod}),
        patch("scanner.cli.VideoProcessor", mocks["processor_cls"]),
        patch("scanner.cli.sidecar_exists", return_value=mocks["sidecar_exists_return"]),
    ):
        return runner.invoke(main, args, catch_exceptions=catch_exceptions)


# ---------------------------------------------------------------------------
# Ollama connectivity check
# ---------------------------------------------------------------------------

class TestOllamaConnectivity:
    def test_exits_with_error_when_ollama_unreachable(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches(ollama_list_side_effect=ConnectionRefusedError("refused"))
        result = _run(["--folder", str(tmp_path)], mocks)
        assert result.exit_code == 1
        assert "Cannot connect to Ollama" in result.output

    def test_proceeds_when_ollama_reachable(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        result = _run(["--folder", str(tmp_path)], mocks)
        assert result.exit_code == 0


# ---------------------------------------------------------------------------
# Video discovery
# ---------------------------------------------------------------------------

class TestVideoDiscovery:
    def test_exits_cleanly_when_no_videos_found(self, tmp_path):
        mocks = _base_patches()
        result = _run(["--folder", str(tmp_path)], mocks)
        assert result.exit_code == 0
        assert "No video files found" in result.output

    def test_discovers_supported_extensions(self, tmp_path):
        _make_video_files(tmp_path, ["a.mp4", "b.mkv", "c.txt"])
        mocks = _base_patches()
        result = _run(["--folder", str(tmp_path)], mocks)
        assert result.exit_code == 0
        # processor.process should only be called for video files
        assert mocks["processor"].process.call_count == 2

    def test_discovers_uppercase_extensions(self, tmp_path):
        _make_video_files(tmp_path, ["IMG_0001.MOV", "clip.Mp4"])
        mocks = _base_patches()
        _run(["--folder", str(tmp_path)], mocks)
        assert mocks["processor"].process.call_count == 2

    def test_ignores_non_video_files(self, tmp_path):
        _make_video_files(tmp_path, ["notes.txt", "clip.mp4.json"])
        mocks = _base_patches()
        result = _run(["--folder", str(tmp_path)], mocks)
        mocks["processor"].process.assert_not_called()
        assert "No video files found" in result.output

    def test_non_recursive_does_not_descend(self, tmp_path):
        sub = tmp_path / "sub"
        sub.mkdir()
        (sub / "video.mp4").write_bytes(b"fake")
        mocks = _base_patches()
        result = _run(["--folder", str(tmp_path)], mocks)
        # no videos at top level → "No video files found"
        assert "No video files found" in result.output
        assert mocks["processor"].process.call_count == 0

    def test_recursive_flag_descends_into_subdirs(self, tmp_path):
        sub = tmp_path / "sub"
        sub.mkdir()
        (sub / "video.mp4").write_bytes(b"fake")
        mocks = _base_patches()
        result = _run(["--folder", str(tmp_path), "--recursive"], mocks)
        assert mocks["processor"].process.call_count == 1


# ---------------------------------------------------------------------------
# Sidecar skip logic
# ---------------------------------------------------------------------------

class TestSidecarSkip:
    def test_skips_video_when_sidecar_exists(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches(sidecar_exists_return=True)
        result = _run(["--folder", str(tmp_path)], mocks)
        assert result.exit_code == 0
        mocks["processor"].process.assert_not_called()

    def test_processes_video_when_no_sidecar(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches(sidecar_exists_return=False)
        result = _run(["--folder", str(tmp_path)], mocks)
        assert mocks["processor"].process.call_count == 1


# ---------------------------------------------------------------------------
# WhisperModel loading
# ---------------------------------------------------------------------------

class TestWhisperModelLoading:
    def _run_with_whisper_cls(self, tmp_path, args, mock_whisper_cls):
        import types
        runner = CliRunner()
        mock_ollama_client = MagicMock()
        mock_processor = MagicMock()

        mock_ollama_mod = types.ModuleType("ollama")
        mock_ollama_mod.Client = MagicMock(return_value=mock_ollama_client)

        mock_fw_mod = types.ModuleType("faster_whisper")
        mock_fw_mod.WhisperModel = mock_whisper_cls

        with (
            patch.dict("sys.modules", {"ollama": mock_ollama_mod, "faster_whisper": mock_fw_mod}),
            patch("scanner.cli.VideoProcessor", return_value=mock_processor),
            patch("scanner.cli.sidecar_exists", return_value=False),
        ):
            runner.invoke(main, args)

    def test_whisper_model_loaded_with_correct_name(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mock_whisper_cls = MagicMock(return_value=MagicMock())
        self._run_with_whisper_cls(
            tmp_path, ["--folder", str(tmp_path), "--whisper-model", "small"], mock_whisper_cls
        )
        call_args = mock_whisper_cls.call_args
        assert call_args[0][0] == "small"

    def test_whisper_model_default_is_base(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mock_whisper_cls = MagicMock(return_value=MagicMock())
        self._run_with_whisper_cls(
            tmp_path, ["--folder", str(tmp_path)], mock_whisper_cls
        )
        call_args = mock_whisper_cls.call_args
        assert call_args[0][0] == "base"


# ---------------------------------------------------------------------------
# VideoProcessor construction
# ---------------------------------------------------------------------------

class TestVideoProcessorConstruction:
    def _run_with_processor_cls(self, tmp_path, args, mock_processor_cls):
        import types
        runner = CliRunner()
        mock_ollama_client = MagicMock()

        mock_ollama_mod = types.ModuleType("ollama")
        mock_ollama_mod.Client = MagicMock(return_value=mock_ollama_client)

        mock_fw_mod = types.ModuleType("faster_whisper")
        mock_fw_mod.WhisperModel = MagicMock(return_value=MagicMock())

        with (
            patch.dict("sys.modules", {"ollama": mock_ollama_mod, "faster_whisper": mock_fw_mod}),
            patch("scanner.cli.VideoProcessor", mock_processor_cls),
            patch("scanner.cli.sidecar_exists", return_value=False),
        ):
            runner.invoke(main, args)

    def test_processor_created_with_correct_model(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mock_processor_cls = MagicMock(return_value=MagicMock())
        self._run_with_processor_cls(
            tmp_path, ["--folder", str(tmp_path), "--model", "custom:7b"], mock_processor_cls
        )
        _, kwargs = mock_processor_cls.call_args
        assert kwargs["model"] == "custom:7b"

    def test_processor_created_with_correct_prompt(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mock_processor_cls = MagicMock(return_value=MagicMock())
        custom_prompt = "What objects are visible?"
        self._run_with_processor_cls(
            tmp_path, ["--folder", str(tmp_path), "--prompt", custom_prompt], mock_processor_cls
        )
        _, kwargs = mock_processor_cls.call_args
        assert kwargs["prompt"] == custom_prompt


# ---------------------------------------------------------------------------
# Summary output
# ---------------------------------------------------------------------------

class TestSummaryOutput:
    def test_summary_shows_processed_count(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        result = _run(["--folder", str(tmp_path)], mocks)
        assert "processed=1" in result.output

    def test_summary_shows_skipped_count(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches(sidecar_exists_return=True)
        result = _run(["--folder", str(tmp_path)], mocks)
        assert "skipped=1" in result.output

    def test_summary_shows_failed_count(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches(process_side_effect=RuntimeError("boom"))
        result = _run(["--folder", str(tmp_path)], mocks)
        assert "failed=1" in result.output


# ---------------------------------------------------------------------------
# Required options
# ---------------------------------------------------------------------------

class TestRequiredOptions:
    def test_missing_folder_shows_error(self):
        runner = CliRunner()
        result = runner.invoke(main, [])
        assert result.exit_code != 0
        assert "Missing option" in result.output or "missing" in result.output.lower()


# ---------------------------------------------------------------------------
# Google vision backend
# ---------------------------------------------------------------------------

def _run_google(args: list[str], mocks: dict, *, catch_exceptions: bool = False) -> object:
    """Run CLI with google.generativeai and faster_whisper patched."""
    runner = CliRunner()
    import types

    mock_genai_mod = types.ModuleType("google.generativeai")
    mock_gemini_model = MagicMock()
    mock_gemini_model.generate_content.return_value = MagicMock(text="description")
    mock_genai_mod.configure = MagicMock()
    mock_genai_mod.GenerativeModel = MagicMock(return_value=mock_gemini_model)

    mock_google_mod = types.ModuleType("google")
    mock_google_mod.generativeai = mock_genai_mod  # type: ignore[attr-defined]

    mock_fw_mod = types.ModuleType("faster_whisper")
    mock_fw_mod.WhisperModel = MagicMock(return_value=mocks["whisper"])

    with (
        patch.dict(
            "sys.modules",
            {
                "google": mock_google_mod,
                "google.generativeai": mock_genai_mod,
                "faster_whisper": mock_fw_mod,
            },
        ),
        patch("scanner.cli.VideoProcessor", return_value=mocks["processor"]),
        patch("scanner.cli.sidecar_exists", return_value=mocks["sidecar_exists_return"]),
    ):
        return runner.invoke(main, args, catch_exceptions=catch_exceptions)


class TestGoogleVisionBackend:
    def test_exits_with_error_when_no_api_key(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        result = _run_google(
            ["--folder", str(tmp_path), "--vision-backend", "google"],
            mocks,
        )
        assert result.exit_code == 1
        assert "google-api-key" in result.output or "GOOGLE_API_KEY" in result.output

    def test_proceeds_when_api_key_provided(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        result = _run_google(
            ["--folder", str(tmp_path), "--vision-backend", "google", "--google-api-key", "key123"],
            mocks,
        )
        assert result.exit_code == 0

    def test_ollama_not_contacted_for_google_backend(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        # If ollama were contacted it would raise since no ollama module is patched in
        result = _run_google(
            ["--folder", str(tmp_path), "--vision-backend", "google", "--google-api-key", "key123"],
            mocks,
        )
        assert result.exit_code == 0
        mocks["ollama_client"].list.assert_not_called()

    def test_api_key_from_env_var(self, tmp_path):
        import os

        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        runner = CliRunner()
        import types

        mock_genai_mod = types.ModuleType("google.generativeai")
        mock_genai_mod.configure = MagicMock()
        mock_genai_mod.GenerativeModel = MagicMock(return_value=MagicMock())
        mock_google_mod = types.ModuleType("google")
        mock_google_mod.generativeai = mock_genai_mod  # type: ignore[attr-defined]
        mock_fw_mod = types.ModuleType("faster_whisper")
        mock_fw_mod.WhisperModel = MagicMock(return_value=mocks["whisper"])

        with (
            patch.dict(
                "sys.modules",
                {"google": mock_google_mod, "google.generativeai": mock_genai_mod, "faster_whisper": mock_fw_mod},
            ),
            patch("scanner.cli.VideoProcessor", return_value=mocks["processor"]),
            patch("scanner.cli.sidecar_exists", return_value=False),
            patch.dict(os.environ, {"GOOGLE_API_KEY": "env-key"}),
        ):
            result = runner.invoke(
                main, ["--folder", str(tmp_path), "--vision-backend", "google"]
            )
        assert result.exit_code == 0


# ---------------------------------------------------------------------------
# Claude CLI vision backend
# ---------------------------------------------------------------------------

def _run_claude(
    args: list[str],
    mocks: dict,
    *,
    catch_exceptions: bool = False,
    preflight_error: Exception | None = None,
) -> object:
    """Run the CLI with the Claude backend; faster_whisper, preflight and processor are patched."""
    import types

    runner = CliRunner()
    mock_fw_mod = types.ModuleType("faster_whisper")
    mock_fw_mod.WhisperModel = MagicMock(return_value=mocks["whisper"])  # type: ignore[attr-defined]
    mocks["whisper_cls"] = mock_fw_mod.WhisperModel
    processor_cls = MagicMock(return_value=mocks["processor"])
    mocks["processor_cls"] = processor_cls

    with (
        patch.dict("sys.modules", {"faster_whisper": mock_fw_mod}),
        patch("scanner.cli.VideoProcessor", processor_cls),
        patch("scanner.cli.sidecar_exists", return_value=mocks["sidecar_exists_return"]),
        patch("scanner.cli.check_claude_cli", side_effect=preflight_error) as preflight,
    ):
        mocks["preflight"] = preflight
        return runner.invoke(main, args, catch_exceptions=catch_exceptions)


class TestClaudeCliBackend:
    def test_claude_backend_builds_claude_analyzer(self, tmp_path):
        from scanner.analysis.claude_cli import ClaudeCliAnalyzer

        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        result = _run_claude(["--folder", str(tmp_path), "--vision-backend", "claude-cli"], mocks)
        assert result.exit_code == 0
        kwargs = mocks["processor_cls"].call_args.kwargs
        assert isinstance(kwargs["analyzer"], ClaudeCliAnalyzer)

    def test_sidecar_model_label_uses_claude_cli_prefix(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        _run_claude(["--folder", str(tmp_path), "--vision-backend", "claude-cli"], mocks)
        assert mocks["processor_cls"].call_args.kwargs["model"] == "claude-cli:sonnet"

    def test_model_option_overrides_default_alias(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        _run_claude(
            ["--folder", str(tmp_path), "--vision-backend", "claude-cli", "--model", "opus"],
            mocks,
        )
        assert mocks["processor_cls"].call_args.kwargs["model"] == "claude-cli:opus"

    def test_ollama_not_contacted_for_claude_backend(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        result = _run_claude(["--folder", str(tmp_path), "--vision-backend", "claude-cli"], mocks)
        assert result.exit_code == 0
        mocks["ollama_client"].list.assert_not_called()

    def test_default_backend_is_still_ollama(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        result = _run(["--folder", str(tmp_path)], mocks)
        assert result.exit_code == 0
        mocks["ollama_client"].list.assert_called_once()


class TestClaudeModelValidation:
    @pytest.mark.parametrize("bad", ["--dangerous", "-x", "a b", "a;b"])
    def test_invalid_model_is_rejected_before_any_work(self, tmp_path, bad):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        result = _run_claude(
            ["--folder", str(tmp_path), "--vision-backend", "claude-cli", "--model", bad],
            mocks,
        )
        assert result.exit_code == 1
        assert "invalid --model" in result.output
        mocks["processor"].process.assert_not_called()

    @pytest.mark.parametrize("good", ["sonnet", "opus", "claude-sonnet-5-5", "sonnet[1m]"])
    def test_valid_model_values_are_accepted(self, tmp_path, good):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        result = _run_claude(
            ["--folder", str(tmp_path), "--vision-backend", "claude-cli", "--model", good],
            mocks,
        )
        assert result.exit_code == 0


class TestExitCodesAndLimitStop:
    def test_all_videos_processed_exits_zero(self, tmp_path):
        _make_video_files(tmp_path, ["a.mp4", "b.mp4"])
        mocks = _base_patches()
        result = _run(["--folder", str(tmp_path)], mocks)
        assert result.exit_code == 0

    def test_failed_video_exits_one_on_default_backend(self, tmp_path):
        _make_video_files(tmp_path, ["a.mp4"])
        mocks = _base_patches(process_side_effect=RuntimeError("boom"))
        result = _run(["--folder", str(tmp_path)], mocks)
        assert result.exit_code == 1
        assert "failed=1" in result.output

    def test_failure_does_not_abort_batch(self, tmp_path):
        _make_video_files(tmp_path, ["a.mp4", "b.mp4", "c.mp4"])
        mocks = _base_patches(process_side_effect=[RuntimeError("boom"), None, None])
        result = _run(["--folder", str(tmp_path)], mocks)
        assert mocks["processor"].process.call_count == 3
        assert "processed=2" in result.output and "failed=1" in result.output

    def test_usage_limit_stops_batch_and_exits_two(self, tmp_path):
        from scanner.errors import UsageLimitReached

        _make_video_files(tmp_path, ["a.mp4", "b.mp4", "c.mp4", "d.mp4", "e.mp4"])
        mocks = _base_patches(
            process_side_effect=[None, None, UsageLimitReached("limit"), None, None]
        )
        result = _run_claude(
            ["--folder", str(tmp_path), "--vision-backend", "claude-cli"], mocks
        )
        assert result.exit_code == 2
        assert mocks["processor"].process.call_count == 3
        assert "processed=2" in result.output
        assert (
            "Stopped: Claude usage limit reached after 2 completed video(s). "
            "Re-run later to resume." in result.output
        )

    def test_usage_limit_on_first_video_reports_zero_completed(self, tmp_path):
        from scanner.errors import UsageLimitReached

        _make_video_files(tmp_path, ["a.mp4", "b.mp4"])
        mocks = _base_patches(process_side_effect=UsageLimitReached("limit"))
        result = _run_claude(
            ["--folder", str(tmp_path), "--vision-backend", "claude-cli"], mocks
        )
        assert result.exit_code == 2
        assert mocks["processor"].process.call_count == 1
        assert "after 0 completed video(s)" in result.output


class TestClaudeTuningOptions:
    def test_defaults_are_passed_to_processor_and_analyzer(self, tmp_path):
        _make_video_files(tmp_path, ["a.mp4"])
        mocks = _base_patches()
        _run_claude(["--folder", str(tmp_path), "--vision-backend", "claude-cli"], mocks)
        kwargs = mocks["processor_cls"].call_args.kwargs
        assert kwargs["max_vision_frames"] == 20
        assert kwargs["analyzer"]._frames_per_request == 5

    def test_custom_values_are_passed_through(self, tmp_path):
        _make_video_files(tmp_path, ["a.mp4"])
        mocks = _base_patches()
        _run_claude(
            [
                "--folder", str(tmp_path), "--vision-backend", "claude-cli",
                "--claude-batch-size", "3", "--claude-max-frames", "9",
            ],
            mocks,
        )
        kwargs = mocks["processor_cls"].call_args.kwargs
        assert kwargs["max_vision_frames"] == 9
        assert kwargs["analyzer"]._frames_per_request == 3

    @pytest.mark.parametrize("option", ["--claude-batch-size", "--claude-max-frames"])
    def test_values_below_one_are_rejected(self, tmp_path, option):
        _make_video_files(tmp_path, ["a.mp4"])
        mocks = _base_patches()
        result = _run_claude(
            ["--folder", str(tmp_path), "--vision-backend", "claude-cli", option, "0"], mocks
        )
        assert result.exit_code == 2
        mocks["processor"].process.assert_not_called()

    def test_other_backends_get_no_frame_cap(self, tmp_path):
        _make_video_files(tmp_path, ["a.mp4"])
        mocks = _base_patches()
        _run(["--folder", str(tmp_path)], mocks)
        kwargs = mocks["processor_cls"].call_args.kwargs if "processor_cls" in mocks else {}
        assert kwargs.get("max_vision_frames") is None


class TestClaudePreflight:
    @pytest.mark.parametrize(
        "message",
        [
            "Claude CLI not found. Install Claude Code and make sure 'claude' is on PATH.",
            "Claude CLI is not logged in. Run 'claude auth login' and retry.",
            "Claude CLI did not respond to 'claude auth status' within 5 seconds.",
        ],
    )
    def test_setup_failure_prints_message_and_exits_one_before_any_work(self, tmp_path, message):
        from scanner.errors import ClaudeCliSetupError

        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        result = _run_claude(
            ["--folder", str(tmp_path), "--vision-backend", "claude-cli"],
            mocks,
            preflight_error=ClaudeCliSetupError(message),
        )
        assert result.exit_code == 1
        assert f"ERROR: {message}" in result.output
        mocks["whisper_cls"].assert_not_called()
        mocks["processor"].process.assert_not_called()

    def test_preflight_runs_once_for_the_claude_backend(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        _run_claude(["--folder", str(tmp_path), "--vision-backend", "claude-cli"], mocks)
        mocks["preflight"].assert_called_once()

    def test_preflight_not_run_for_other_backends(self, tmp_path):
        _make_video_files(tmp_path, ["clip.mp4"])
        mocks = _base_patches()
        with patch("scanner.cli.check_claude_cli") as preflight:
            _run(["--folder", str(tmp_path)], mocks)
        preflight.assert_not_called()

    def test_timed_out_video_is_failed_and_next_video_still_processed(self, tmp_path):
        from scanner.errors import VisionBackendError

        _make_video_files(tmp_path, ["a.mp4", "b.mp4"])
        mocks = _base_patches(
            process_side_effect=[VisionBackendError("Claude request timed out after 120s"), None]
        )
        result = _run_claude(
            ["--folder", str(tmp_path), "--vision-backend", "claude-cli"], mocks
        )
        assert mocks["processor"].process.call_count == 2
        assert "processed=1" in result.output and "failed=1" in result.output
        assert result.exit_code == 1


class TestOnlyOption:
    def test_only_processes_just_the_named_videos(self, tmp_path):
        files = _make_video_files(tmp_path, ["a.mp4", "b.mp4", "c.mp4"])
        mocks = _base_patches()
        result = _run(
            ["--folder", str(tmp_path), "--only", str(files[0]), "--only", str(files[2])], mocks
        )
        assert result.exit_code == 0
        processed = [c.args[0] for c in mocks["processor"].process.call_args_list]
        assert processed == [files[0].resolve(), files[2].resolve()]

    def test_without_only_everything_is_processed(self, tmp_path):
        _make_video_files(tmp_path, ["a.mp4", "b.mp4"])
        mocks = _base_patches()
        _run(["--folder", str(tmp_path)], mocks)
        assert mocks["processor"].process.call_count == 2

    def test_only_skips_when_sidecar_exists(self, tmp_path):
        files = _make_video_files(tmp_path, ["a.mp4"])
        mocks = _base_patches(sidecar_exists_return=True)
        result = _run(["--folder", str(tmp_path), "--only", str(files[0])], mocks)
        assert result.exit_code == 0 and mocks["processor"].process.call_count == 0

    def test_only_outside_folder_is_refused_before_any_work(self, tmp_path):
        folder = tmp_path / "videos"
        folder.mkdir()
        outside = _make_video_files(tmp_path, ["x.mp4"])[0]
        mocks = _base_patches()
        result = _run(["--folder", str(folder), "--only", str(outside)], mocks)
        assert result.exit_code == 1
        assert f"--only {outside} is not a supported video inside {folder}" in result.output
        mocks["ollama_client"].list.assert_not_called()
        assert mocks["processor"].process.call_count == 0

    def test_only_rejects_missing_and_unsupported_files(self, tmp_path):
        note = tmp_path / "notes.txt"
        note.write_text("x")
        for bad in (tmp_path / "missing.mp4", note):
            mocks = _base_patches()
            result = _run(["--folder", str(tmp_path), "--only", str(bad)], mocks)
            assert result.exit_code == 1 and "is not a supported video" in result.output

    def test_only_accepts_files_in_subfolders(self, tmp_path):
        sub = tmp_path / "sub"
        sub.mkdir()
        video = _make_video_files(sub, ["a.mp4"])[0]
        mocks = _base_patches()
        assert _run(["--folder", str(tmp_path), "--only", str(video)], mocks).exit_code == 0
        assert mocks["processor"].process.call_count == 1

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from scanner.errors import (
    ClaudeCliSetupError,
    PlanningError,
    RenderError,
    UsageLimitReached,
)
from scanner.film.cli import main
from scanner.film.models import EditPlan, LibraryVideo, Part
from scanner.film.planner import PlanOutcome

SECRET = "SECRET-SCENARIO"
DESC = "PRIVATE-DESCRIPTION"


def make_library(folder: Path, count=2):
    return [
        LibraryVideo(f"v{i:02d}", folder / f"{i}.mov", 30.0, DESC)
        for i in range(1, count + 1)
    ]


def make_plan(folder: Path, scenario=SECRET):
    parts = [
        Part(folder / "1.mov", 0.0, 5.0, "r"),
        Part(folder / "2.mov", 1.0, 4.0, "r"),
    ]
    return EditPlan(scenario, 60.0, 12, "Title", parts)


class Env:
    """Patches every collaborator of the film command and records calls."""

    def __init__(self, tmp_path: Path, library=None, skipped=0):
        self.folder = tmp_path / "media"
        self.folder.mkdir()
        self.out = tmp_path / "out" / "film.mp4"
        self.out.parent.mkdir()
        self.library = make_library(self.folder) if library is None else library
        self.skipped = skipped
        self.plan_film = MagicMock()
        self.render_film = MagicMock(return_value=8.4)
        self.preflight = MagicMock()
        self.which = MagicMock(return_value="/usr/bin/tool")
        self.encoders = MagicMock(return_value=[])

    def run(self, *args, scenario=SECRET, catch_exceptions=False):
        if self.plan_film.side_effect is None and not isinstance(
            self.plan_film.return_value, PlanOutcome
        ):
            self.plan_film.return_value = PlanOutcome(
                make_plan(self.folder, scenario), []
            )
        argv = ["--folder", str(self.folder), "--output", str(self.out)]
        if (
            scenario is not None
            and "--scenario-file" not in args
            and "--scenario" not in args
        ):
            argv += ["--scenario", scenario]
        argv += list(args)
        with (
            patch(
                "scanner.film.cli.load_library",
                return_value=(self.library, self.skipped),
            ) as load,
            patch("scanner.film.cli.plan_film", self.plan_film),
            patch("scanner.film.cli.render_film", self.render_film),
            patch("scanner.film.cli.check_claude_cli", self.preflight),
            patch("scanner.film.cli.shutil.which", self.which),
            patch("scanner.film.cli.missing_encoders", self.encoders),
        ):
            self.load = load
            return CliRunner().invoke(main, argv, catch_exceptions=catch_exceptions)

    @property
    def plan_file(self) -> Path:
        return self.out.with_name("film.plan.json")


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def test_happy_path_writes_plan_and_prints_summary(env):
    result = env.run()
    assert result.exit_code == 0, result.output
    assert env.plan_file.exists()
    assert json.loads(env.plan_file.read_text(encoding="utf-8"))["version"] == 1
    assert "Plan saved: film.plan.json" in result.output
    assert f"Film written: {env.out}" in result.output
    assert (
        "Parts: 2 | Length: 8.4s (target 60.0s) | Videos used: 2 of 2 | Skipped"
        in result.output
    )
    env.render_film.assert_called_once()
    assert env.render_film.call_args.args[1] == env.out.resolve()


def test_existing_output_is_refused_untouched(env):
    env.out.write_bytes(b"old")
    result = env.run()
    assert result.exit_code == 1
    assert "already exists. Use --force to overwrite." in result.output
    assert env.out.read_bytes() == b"old"
    env.plan_film.assert_not_called()


def test_force_allows_overwrite(env):
    env.out.write_bytes(b"old")
    assert env.run("--force").exit_code == 0


def test_existing_plan_file_is_protected_unless_forced(env):
    env.plan_file.write_text("hand edited", encoding="utf-8")
    result = env.run()
    assert result.exit_code == 1 and "film.plan.json already exists" in result.output
    assert env.plan_file.read_text(encoding="utf-8") == "hand edited"
    assert env.run("--force").exit_code == 0


def test_empty_library_hints_at_scan_and_makes_no_request(tmp_path):
    env = Env(tmp_path, library=[])
    result = env.run()
    assert result.exit_code == 1
    assert (
        "No analyzed videos found" in result.output and "scan --folder" in result.output
    )
    env.preflight.assert_not_called()
    env.plan_film.assert_not_called()


def test_skipped_videos_give_warning(tmp_path):
    env = Env(tmp_path, skipped=3)
    assert "3 video(s) skipped (no description sidecar)" in env.run().output


def test_missing_ffmpeg_message(env):
    env.which.return_value = None
    result = env.run()
    assert result.exit_code == 1
    assert (
        "ffmpeg not found. Install ffmpeg and make sure it is on PATH." in result.output
    )
    env.plan_film.assert_not_called()


def test_usage_limit_exits_2_without_plan_or_film(env):
    env.plan_film.side_effect = UsageLimitReached("limit")
    result = env.run()
    assert result.exit_code == 2
    assert "usage limit" in result.output.lower()
    assert not env.plan_file.exists() and not env.out.exists()
    env.render_film.assert_not_called()


def test_planning_error_exits_1_without_plan(env):
    env.plan_film.side_effect = PlanningError("nothing usable")
    result = env.run()
    assert result.exit_code == 1 and "nothing usable" in result.output
    assert not env.plan_file.exists()


def test_render_error_exits_1_and_keeps_plan(env):
    env.render_film.side_effect = RenderError("ffmpeg failed")
    result = env.run()
    assert result.exit_code == 1 and "ffmpeg failed" in result.output
    assert env.plan_file.exists() and not env.out.exists()


@pytest.mark.parametrize(
    "error",
    [
        ClaudeCliSetupError("Claude CLI not found."),
        ClaudeCliSetupError("not logged in"),
    ],
)
def test_preflight_failure_exits_1_without_planning(env, error):
    env.preflight.side_effect = error
    result = env.run()
    assert result.exit_code == 1 and str(error) in result.output
    env.plan_film.assert_not_called()


def test_scenario_from_file(env, tmp_path):
    scenario_file = tmp_path / "s.txt"
    scenario_file.write_text("Сценарій: подорож", encoding="utf-8")
    result = env.run("--scenario-file", str(scenario_file), scenario=None)
    assert result.exit_code == 0, result.output
    request = env.plan_film.call_args.args[0]
    assert request.scenario == "Сценарій: подорож"


def test_both_or_neither_scenario_rejected_before_any_work(env, tmp_path):
    scenario_file = tmp_path / "s.txt"
    scenario_file.write_text("x", encoding="utf-8")
    both = env.run(
        "--scenario", "a", "--scenario-file", str(scenario_file), scenario=None
    )
    neither = env.run(scenario=None)
    for result in (both, neither):
        assert (
            result.exit_code != 0
            and "exactly one of --scenario or --scenario-file" in result.output
        )
    env.load.assert_not_called()
    env.plan_film.assert_not_called()


def test_overlong_or_blank_scenario_rejected(env):
    from scanner.config import FILM_MAX_SCENARIO_CHARS

    assert env.run(scenario="x" * (FILM_MAX_SCENARIO_CHARS + 1)).exit_code == 1
    assert env.run(scenario="   ").exit_code == 1
    env.plan_film.assert_not_called()


@pytest.mark.parametrize("model", ["bad model", "-x", "a;b"])
def test_model_is_validated(env, model):
    result = env.run("--model", model)
    assert result.exit_code == 1 and "invalid --model" in result.output
    env.plan_film.assert_not_called()


def test_model_reaches_the_planner(env):
    with patch("scanner.film.cli.ClaudeCliTextPlanner") as planner_cls:
        env.run("--model", "opus")
    assert planner_cls.call_args.kwargs["model"] == "opus"


def test_output_must_be_mp4_in_existing_folder(env, tmp_path):
    env.out = tmp_path / "out" / "film.mkv"
    assert env.run().exit_code == 1
    env.out = tmp_path / "missing" / "film.mp4"
    result = env.run()
    assert result.exit_code == 1 and "Output folder does not exist" in result.output


def test_nothing_sensitive_logged_at_info_or_above(env, caplog):
    caplog.set_level(logging.INFO)
    env.run()
    assert SECRET not in caplog.text and DESC not in caplog.text


def test_sources_and_sidecars_unchanged(env):
    video = env.folder / "1.mov"
    video.write_bytes(b"video")
    sidecar = env.folder / "1.mov.json"
    sidecar.write_text("{}", encoding="utf-8")
    before = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in env.folder.iterdir()
    }
    env.run()
    after = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in env.folder.iterdir()
    }
    assert before == after


# ---------------------------------------------------------------------------
# User story 2: --plan-only and --plan
# ---------------------------------------------------------------------------


def test_plan_only_writes_plan_and_no_film_and_needs_no_ffmpeg(env):
    env.which.return_value = None  # ffmpeg absent must not matter
    result = env.run("--plan-only")
    assert result.exit_code == 0, result.output
    assert env.plan_file.exists() and not env.out.exists()
    assert "Plan saved: film.plan.json" in result.output and "Parts: 2" in result.output
    assert "Film written" not in result.output
    env.render_film.assert_not_called()


def test_plan_only_allows_existing_film_but_protects_plan_file(env):
    env.out.write_bytes(b"old")
    assert env.run("--plan-only").exit_code == 0
    assert env.out.read_bytes() == b"old"
    assert "already exists" in env.run("--plan-only").output


class PlanEnv(Env):
    """Build-from-plan runs: real plan file and real source files, probe patched."""

    def __init__(self, tmp_path, real=30.0, sidecar=30.0):
        super().__init__(tmp_path)
        self.real, self.sidecar = real, sidecar
        for name in ("1.mov", "2.mov"):
            (self.folder / name).write_bytes(b"x")
        from scanner.film.plan_io import write_plan

        self.plan = tmp_path / "mine.plan.json"
        write_plan(make_plan(self.folder), self.plan)

    def build(self, *extra, plan=None):
        from scanner.models import RenderInfo

        info = RenderInfo(self.real, 1920, 1080, 0, True, False)
        argv = ["--folder", str(self.folder), "--output", str(self.out)]
        argv += ["--plan", str(plan or self.plan), *extra]
        with (
            patch("scanner.film.cli.probe_render_info", return_value=info),
            patch("scanner.film.cli._sidecar_duration", return_value=self.sidecar),
            patch("scanner.film.cli.plan_film", self.plan_film),
            patch("scanner.film.cli.render_film", self.render_film),
            patch("scanner.film.cli.check_claude_cli", self.preflight),
            patch("scanner.film.cli.load_library") as load,
            patch("scanner.film.cli.shutil.which", self.which),
            patch("scanner.film.cli.missing_encoders", self.encoders),
        ):
            self.load = load
            return CliRunner().invoke(main, argv, catch_exceptions=False)


@pytest.fixture
def penv(tmp_path):
    return PlanEnv(tmp_path)


def test_build_from_plan_makes_no_planning_request(penv):
    result = penv.build()
    assert result.exit_code == 0, result.output
    penv.plan_film.assert_not_called()
    penv.preflight.assert_not_called()
    penv.load.assert_not_called()
    penv.render_film.assert_called_once()
    rendered_plan = penv.render_film.call_args.args[0]
    assert [p.end for p in rendered_plan.parts] == [5.0, 4.0]
    assert "Parts: 2" in result.output and "Videos used: 2" in result.output


def test_edited_plan_is_what_gets_rendered(penv):
    data = json.loads(penv.plan.read_text(encoding="utf-8"))
    data["parts"][0]["end"] = 9.0
    penv.plan.write_text(json.dumps(data), encoding="utf-8")
    penv.build()
    assert penv.render_film.call_args.args[0].parts[0].end == 9.0


def test_build_from_plan_leaves_the_plan_file_alone(penv):
    before = penv.plan.read_bytes()
    penv.build()
    assert penv.plan.read_bytes() == before
    assert not penv.plan_file.exists()


@pytest.mark.parametrize(
    "extra", [["--plan-only"], ["--scenario", "x"], ["--scenario-file", __file__]]
)
def test_plan_with_conflicting_options_rejected_before_any_work(penv, extra):
    result = penv.build(*extra)
    assert result.exit_code != 0 and "--plan cannot be combined" in result.output
    penv.render_film.assert_not_called()


def test_part_beyond_real_duration_refused_by_position(penv):
    data = json.loads(penv.plan.read_text(encoding="utf-8"))
    data["parts"][1]["end"] = 75.0
    penv.plan.write_text(json.dumps(data), encoding="utf-8")
    result = penv.build()
    assert result.exit_code == 1
    assert "Part 2 (2.mov): ends at 75.0s but the video is 30.0s long." in result.output
    penv.render_film.assert_not_called()
    assert not penv.out.exists()


def test_missing_source_refused(penv):
    (penv.folder / "1.mov").unlink()
    result = penv.build()
    assert result.exit_code == 1 and "Part 1 (1.mov): file not found." in result.output
    penv.render_film.assert_not_called()


def test_changed_video_refused(tmp_path):
    penv = PlanEnv(tmp_path, real=30.0, sidecar=20.0)
    result = penv.build()
    assert result.exit_code == 1 and "differs from its description" in result.output
    penv.render_film.assert_not_called()


def test_bad_plan_file_exits_1(penv):
    penv.plan.write_text("{nope", encoding="utf-8")
    result = penv.build()
    assert result.exit_code == 1 and "not valid JSON" in result.output


def test_build_from_plan_refuses_existing_output(penv):
    penv.out.write_bytes(b"old")
    result = penv.build()
    assert result.exit_code == 1 and "already exists" in result.output
    assert penv.build("--force").exit_code == 0


def test_default_plan_path_is_output_name_plan_json(env):
    env.run()
    assert env.plan_file == env.out.parent / "film.plan.json" and env.plan_file.exists()


# ---------------------------------------------------------------------------
# User story 3: --target-seconds and --max-parts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "args",
    [
        ["--target-seconds", "0"],
        ["--target-seconds", "-5"],
        ["--max-parts", "0"],
        ["--max-parts", "101"],
        ["--max-parts", "abc"],
    ],
)
def test_bad_length_options_rejected_before_any_work(env, args):
    result = env.run(*args)
    assert result.exit_code != 0
    env.load.assert_not_called()
    env.plan_film.assert_not_called()
    env.preflight.assert_not_called()
    assert not env.plan_file.exists()


def test_defaults_are_used_and_shown_in_summary(env):
    result = env.run()
    request = env.plan_film.call_args.args[0]
    assert (request.target_seconds, request.max_parts) == (60.0, 12)
    assert "(target 60.0s)" in result.output


def test_options_reach_the_planner_and_the_summary(env):
    result = env.run("--target-seconds", "40", "--max-parts", "8")
    request = env.plan_film.call_args.args[0]
    assert (request.target_seconds, request.max_parts) == (40.0, 8)
    assert "Length: 8.4s (target 40.0s)" in result.output


@pytest.mark.parametrize("value", ["1", "100"])
def test_max_parts_boundaries_accepted(env, value):
    assert env.run("--max-parts", value).exit_code == 0


def test_missing_encoder_is_named_before_any_work(env):
    env.encoders.return_value = ["libx264"]
    result = env.run()
    assert result.exit_code == 1 and "lacks the libx264 encoder" in result.output
    env.plan_film.assert_not_called()


def test_missing_encoder_does_not_block_plan_only(env):
    env.encoders.return_value = ["libx264"]
    assert env.run("--plan-only").exit_code == 0

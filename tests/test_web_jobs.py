from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

import pytest

from scanner.web.jobs import (
    ExistsError,
    JobBusyError,
    JobManager,
    NoJobRunningError,
    NothingToAnalyzeError,
    RequestError,
    validate_clip_request,
    validate_film_request,
)
from scanner.web.library import VideoEntry


class FakeProc:
    """A child that yields queued lines; optionally hangs until signalled."""

    def __init__(
        self, lines=(), code=0, hang=False, on_start=None, stop_on="interrupt"
    ):
        self.lines, self.code, self.hang = list(lines), code, hang
        self.signals: list[str] = []
        self._stop = threading.Event()
        self._stop_on = stop_on
        self.on_start = on_start
        self.stdout = self._read()

    def _read(self):
        if self.on_start:
            self.on_start()
        yield from self.lines
        if self.hang:
            self._stop.wait(5)

    def wait(self, timeout=None):
        return self.code

    def _record(self, name):
        self.signals.append(name)
        if name == self._stop_on or name == "kill":
            self._stop.set()

    def interrupt(self):
        self._record("interrupt")

    def terminate(self):
        self._record("terminate")

    def kill(self):
        self._record("kill")


class FakeLauncher:
    def __init__(self, proc=None, error=None):
        self.proc, self.error = proc, error
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, argv, env):
        self.calls.append((argv, env))
        if self.error:
            raise self.error
        return self.proc


def entries(tmp_path, analyzed=()):
    result = []
    for i in range(1, 4):
        path = tmp_path / f"{i}.mp4"
        path.write_bytes(b"x")
        result.append(VideoEntry(f"v0{i}", f"{i}.mp4", path, 1, 5.0, i in analyzed))
    return result


def make_manager(tmp_path, launcher, analyzed=(), recursive=False, grace=0.3):
    folder = tmp_path
    out = tmp_path.parent / (tmp_path.name + "_films")

    def lister():
        return [
            VideoEntry(
                e.id,
                e.name,
                e.path,
                1,
                5.0,
                e.path.with_name(e.path.name + ".json").exists()
                or e.id in [f"v0{i}" for i in analyzed],
            )
            for e in entries(tmp_path)
        ]

    return JobManager(
        folder,
        out,
        lister,
        recursive=recursive,
        launcher=launcher,
        cancel_grace_s=grace,
    )


def wait_done(manager, timeout=3):
    for _ in range(int(timeout / 0.01)):
        job = manager.current()
        if job and job["state"] != "running":
            return job
        threading.Event().wait(0.01)
    raise AssertionError("job did not finish")


def write_sidecar_file(path: Path):
    Path(str(path) + ".json").write_text("{}", encoding="utf-8")


# --- analyze ----------------------------------------------------------------


def analyze_lines(tmp_path, ids=("2", "3")):
    lines = [
        "INFO: Loading Whisper model 'base' ...",
        "INFO: Found 3 video file(s) in x",
    ]
    lines.append(f"INFO: Skipping {tmp_path}/1.mp4 (sidecar already exists)")
    for i in ids:
        lines.append(f"INFO: Processing {tmp_path}/{i}.mp4 ...")
    return lines


def test_analyze_argv_and_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "t")
    launcher = FakeLauncher(FakeProc([]))
    manager = make_manager(tmp_path, launcher, analyzed=(1,), recursive=True)
    manager.start_analyze()
    wait_done(manager)
    argv, env = launcher.calls[0]
    assert "--folder" in argv and str(tmp_path.resolve()) in argv
    assert argv[argv.index("--vision-backend") + 1] == "claude-cli"
    assert "--recursive" in argv and "--only" not in argv
    assert "ANTHROPIC_API_KEY" not in env and "ANTHROPIC_AUTH_TOKEN" not in env
    assert all(isinstance(a, str) for a in argv)


def test_analyze_progress_and_final_states(tmp_path):
    proc = FakeProc(
        analyze_lines(tmp_path) + ["Done. processed=1, skipped=1, failed=1"],
        code=1,
        on_start=lambda: write_sidecar_file(
            tmp_path / "2.mp4"
        ),  # video 3 never gets one
    )
    manager = make_manager(tmp_path, FakeLauncher(proc), analyzed=(1,))
    job = manager.start_analyze()
    assert [v["state"] for v in job["videos"]] == ["waiting", "waiting"]
    final = wait_done(manager)
    states = {v["id"]: v["state"] for v in final["videos"]}
    assert states == {"v02": "analyzed", "v03": "failed"}
    assert final["progress"] == {"done": 2, "total": 2}
    assert final["state"] == "failed" and "1 video(s) failed" in final["message"]


def test_failure_reason_comes_from_the_traceback(tmp_path):
    lines = analyze_lines(tmp_path, ids=("2",)) + [
        f"ERROR: Failed to process {tmp_path}/2.mp4",
        "Traceback (most recent call last):",
        "  File x",
        "RuntimeError: ffprobe failed for 2.mp4",
        f"INFO: Processing {tmp_path}/3.mp4 ...",
    ]
    manager = make_manager(
        tmp_path, FakeLauncher(FakeProc(lines, code=1)), analyzed=(1,)
    )
    manager.start_analyze()
    final = wait_done(manager)
    failed = next(v for v in final["videos"] if v["id"] == "v02")
    assert (
        failed["state"] == "failed"
        and failed["error"] == "RuntimeError: ffprobe failed for 2.mp4"
    )


def test_success_marks_everything_analyzed(tmp_path):
    def finish_all():
        write_sidecar_file(tmp_path / "2.mp4")
        write_sidecar_file(tmp_path / "3.mp4")

    proc = FakeProc(
        analyze_lines(tmp_path) + ["Done. processed=2, skipped=1, failed=0"],
        code=0,
        on_start=finish_all,
    )
    manager = make_manager(tmp_path, FakeLauncher(proc), analyzed=(1,))
    manager.start_analyze()
    final = wait_done(manager)
    assert final["state"] == "succeeded" and final["stage"] == "done"
    assert final["message"].startswith("Done.")
    assert all(v["state"] == "analyzed" for v in final["videos"])


def test_usage_limit_keeps_finished_and_leaves_rest_not_analyzed(tmp_path):
    lines = analyze_lines(tmp_path, ids=("2", "3")) + [
        f"ERROR: Usage limit reached while processing {tmp_path}/3.mp4",
        "Done. processed=1, skipped=1, failed=0",
        "Stopped: Claude usage limit reached after 1 completed video(s). Re-run later to resume.",
    ]
    proc = FakeProc(
        lines, code=2, on_start=lambda: write_sidecar_file(tmp_path / "2.mp4")
    )
    manager = make_manager(tmp_path, FakeLauncher(proc), analyzed=(1,))
    manager.start_analyze()
    final = wait_done(manager)
    assert final["state"] == "stopped_usage_limit"
    assert "usage limit" in final["message"]
    states = {v["id"]: v["state"] for v in final["videos"]}
    assert states == {"v02": "analyzed", "v03": "not_analyzed"}


def test_setup_failure_leaves_videos_not_analyzed(tmp_path):
    proc = FakeProc(
        ["ERROR: Claude CLI is not logged in. Run 'claude auth login' and retry."],
        code=1,
    )
    manager = make_manager(tmp_path, FakeLauncher(proc), analyzed=(1,))
    manager.start_analyze()
    final = wait_done(manager)
    assert final["state"] == "failed" and "not logged in" in final["message"]
    assert all(v["state"] == "not_analyzed" for v in final["videos"])


def test_single_video_uses_only(tmp_path):
    launcher = FakeLauncher(FakeProc([]))
    manager = make_manager(tmp_path, launcher, analyzed=(1,))
    manager.start_analyze("v03")
    wait_done(manager)
    argv = launcher.calls[0][0]
    assert argv[argv.index("--only") + 1] == str(tmp_path / "3.mp4")


def test_single_video_errors(tmp_path):
    manager = make_manager(tmp_path, FakeLauncher(FakeProc([])), analyzed=(1,))
    with pytest.raises(RequestError):
        manager.start_analyze("v99")
    with pytest.raises(NothingToAnalyzeError):
        manager.start_analyze("v01")


def test_nothing_to_analyze(tmp_path):
    manager = make_manager(tmp_path, FakeLauncher(FakeProc([])), analyzed=(1, 2, 3))
    with pytest.raises(NothingToAnalyzeError):
        manager.start_analyze()


# --- one job at a time, cancel, shutdown ---------------------------------------


def test_second_job_is_refused_while_one_runs(tmp_path):
    proc = FakeProc([], hang=True)
    manager = make_manager(tmp_path, FakeLauncher(proc), analyzed=(1,))
    first = manager.start_analyze()
    with pytest.raises(JobBusyError) as info:
        manager.start_analyze()
    assert info.value.job["id"] == first["id"]
    manager.cancel()


def test_last_job_stays_readable_and_a_new_one_can_start(tmp_path):
    manager = make_manager(tmp_path, FakeLauncher(FakeProc([], code=0)), analyzed=(1,))
    manager.start_analyze()
    first = wait_done(manager)
    assert manager.current()["id"] == first["id"]
    manager.start_analyze()
    wait_done(manager)
    assert manager.current()["id"] != first["id"]


def test_cancel_interrupts_first_and_ends_cancelled(tmp_path):
    proc = FakeProc(
        [f"INFO: Processing {tmp_path}/2.mp4 ..."], hang=True, stop_on="interrupt"
    )
    manager = make_manager(tmp_path, FakeLauncher(proc), analyzed=(1,))
    manager.start_analyze()
    job = manager.cancel()
    assert proc.signals == ["interrupt"]
    assert job["state"] == "cancelled"
    assert {v["state"] for v in job["videos"]} <= {"failed", "not_analyzed"}


def test_cancel_escalates_to_terminate_then_kill(tmp_path, monkeypatch):
    proc = FakeProc([], hang=True, stop_on="kill")
    manager = make_manager(tmp_path, FakeLauncher(proc), analyzed=(1,), grace=0.05)
    monkeypatch.setattr("scanner.web.jobs._ESCALATION_WAIT_S", 0.05)
    manager.start_analyze()
    manager.cancel()
    assert proc.signals == ["interrupt", "terminate", "kill"]


def test_cancel_without_job(tmp_path):
    manager = make_manager(tmp_path, FakeLauncher(FakeProc([])))
    with pytest.raises(NoJobRunningError):
        manager.cancel()


def test_shutdown_stops_a_running_child_and_is_safe_when_idle(tmp_path):
    proc = FakeProc([], hang=True)
    manager = make_manager(tmp_path, FakeLauncher(proc), analyzed=(1,))
    manager.shutdown()
    manager.start_analyze()
    manager.shutdown()
    assert "interrupt" in proc.signals


def test_launcher_failure_ends_failed(tmp_path):
    manager = make_manager(
        tmp_path, FakeLauncher(error=OSError("no python")), analyzed=(1,)
    )
    job = manager.start_analyze()
    assert job["state"] == "failed" and "no python" in job["message"]


# --- film request validation -----------------------------------------------------


def valid(**kw):
    body = {"scenario": "A trip", "name": "trip.mp4"}
    body.update(kw)
    return body


def test_valid_request_defaults(tmp_path):
    req = validate_film_request(valid(), tmp_path)
    assert (req.target_seconds, req.max_parts, req.plan_only, req.overwrite) == (
        60.0,
        12,
        False,
        False,
    )
    assert req.scenario == "A trip" and req.from_plan is None


@pytest.mark.parametrize("scenario", ["", "   ", None, 5, "x" * 4001])
def test_bad_scenarios(tmp_path, scenario):
    with pytest.raises(RequestError) as info:
        validate_film_request(valid(scenario=scenario), tmp_path)
    assert info.value.field == "scenario"


def test_scenario_boundary(tmp_path):
    validate_film_request(valid(scenario="x" * 4000), tmp_path)


@pytest.mark.parametrize("target", [0, -1, "a", True, None])
def test_bad_target(tmp_path, target):
    with pytest.raises(RequestError) as info:
        validate_film_request(valid(target_seconds=target), tmp_path)
    assert info.value.field == "target_seconds"


@pytest.mark.parametrize("parts", [0, 101, 1.5, "3", True])
def test_bad_max_parts(tmp_path, parts):
    with pytest.raises(RequestError) as info:
        validate_film_request(valid(max_parts=parts), tmp_path)
    assert info.value.field == "max_parts"


@pytest.mark.parametrize("parts", [1, 100])
def test_max_parts_boundaries(tmp_path, parts):
    assert validate_film_request(valid(max_parts=parts), tmp_path).max_parts == parts


@pytest.mark.parametrize(
    "name",
    [
        "",
        "trip",
        "trip.avi",
        "a/b.mp4",
        "a\\b.mp4",
        "../x.mp4",
        ".hidden.mp4",
        "a..b.mp4",
        "я.mp4",
        "x" * 97 + ".mp4",
        None,
    ],
)
def test_bad_names(tmp_path, name):
    with pytest.raises(RequestError) as info:
        validate_film_request(valid(name=name), tmp_path)
    assert info.value.field == "name"


def test_name_length_boundary(tmp_path):
    validate_film_request(valid(name="x" * 96 + ".mp4"), tmp_path)


def test_flags_must_be_booleans(tmp_path):
    with pytest.raises(RequestError):
        validate_film_request(valid(plan_only="yes"), tmp_path)
    with pytest.raises(RequestError):
        validate_film_request(valid(overwrite=1), tmp_path)


def test_from_plan_rules(tmp_path):
    (tmp_path / "a.plan.json").write_text("{}")
    req = validate_film_request({"name": "x.mp4", "from_plan": "a.plan.json"}, tmp_path)
    assert req.from_plan == "a.plan.json" and req.scenario == ""
    for body in (
        {"name": "x.mp4", "from_plan": "a.plan.json", "scenario": "s"},
        {"name": "x.mp4", "from_plan": "a.plan.json", "plan_only": True},
        {"name": "x.mp4", "from_plan": "missing.plan.json"},
        {"name": "x.mp4", "from_plan": "../a.plan.json"},
        {"name": "x.mp4", "from_plan": "a.json"},
    ):
        with pytest.raises(RequestError) as info:
            validate_film_request(body, tmp_path)
        assert info.value.field == "from_plan"


# --- film jobs -------------------------------------------------------------------


def film_manager(tmp_path, proc, analyzed=(1,), **kw):
    launcher = FakeLauncher(proc)
    return make_manager(tmp_path, launcher, analyzed=analyzed, **kw), launcher


def film_request(tmp_path, **kw):
    return validate_film_request(valid(**kw), tmp_path)


def test_film_argv_uses_private_scenario_file_and_removes_it(tmp_path):
    seen = {}

    def on_start():
        argv = launcher.calls[0][0]
        path = Path(argv[argv.index("--scenario-file") + 1])
        seen["text"] = path.read_text(encoding="utf-8")
        seen["path"] = path

    proc = FakeProc(
        ["Plan saved: trip.plan.json", "Film written: x", "Parts: 2 | Length: 3.0s"],
        on_start=on_start,
    )
    manager, launcher = film_manager(tmp_path, proc)
    manager.start_film(
        film_request(tmp_path, scenario="SECRET TEXT", target_seconds=40, max_parts=8)
    )
    wait_done(manager)
    argv = launcher.calls[0][0]
    assert "SECRET TEXT" not in argv and "--scenario" not in argv
    assert seen["text"] == "SECRET TEXT"
    assert not seen["path"].exists()
    out = tmp_path.parent / (tmp_path.name + "_films") / "trip.mp4"
    assert argv[argv.index("--output") + 1] == str(out)
    assert argv[argv.index("--target-seconds") + 1] == "40"
    assert argv[argv.index("--max-parts") + 1] == "8"
    assert (
        "--force" not in argv
        and "--plan-only" not in argv
        and "--recursive" not in argv
    )


def test_film_flags_in_argv(tmp_path):
    manager, launcher = film_manager(tmp_path, FakeProc([]), recursive=True)
    manager.start_film(film_request(tmp_path, plan_only=True, overwrite=True))
    wait_done(manager)
    argv = launcher.calls[0][0]
    assert "--plan-only" in argv and "--force" in argv and "--recursive" in argv


def test_film_stage_moves_to_rendering_and_result_is_read(tmp_path):
    out_dir = tmp_path.parent / (tmp_path.name + "_films")
    out_dir.mkdir(exist_ok=True)

    def on_start():
        (out_dir / "trip.plan.json").write_text(
            json.dumps({"parts": [{"start": 0, "end": 5}, {"start": 10, "end": 13.5}]})
        )

    proc = FakeProc(
        [
            "Plan saved: trip.plan.json",
            "Film written: x",
            "Parts: 2 | Length: 8.5s (target 40.0s)",
        ],
        on_start=on_start,
    )
    manager, _ = film_manager(tmp_path, proc)
    manager.start_film(film_request(tmp_path, overwrite=True))
    final = wait_done(manager)
    assert final["state"] == "succeeded"
    assert final["result"] == {
        "plan_name": "trip.plan.json",
        "film_name": "trip.mp4",
        "parts": 2,
        "length_seconds": 8.5,
    }
    assert final["message"].startswith("Parts: 2")
    assert final["progress"] is None


def test_stage_is_planning_until_the_plan_is_saved(tmp_path):
    proc = FakeProc(["INFO: Loading"], hang=True)
    manager, _ = film_manager(tmp_path, proc)
    job = manager.start_film(film_request(tmp_path))
    assert job["stage"] == "planning"
    manager.cancel()


def test_stage_moves_to_rendering_when_the_plan_is_saved(tmp_path):
    seen = []

    class Watching(FakeProc):
        def _read(self):
            yield "Plan saved: trip.plan.json"
            seen.append(manager.current()["stage"])
            self._stop.wait(5)

    manager, _ = film_manager(tmp_path, Watching([], hang=True))
    manager.start_film(film_request(tmp_path))
    for _ in range(100):
        if seen:
            break
        threading.Event().wait(0.01)
    manager.cancel()
    assert seen == ["rendering"]


def test_plan_only_has_no_film_in_result(tmp_path):
    out_dir = tmp_path.parent / (tmp_path.name + "_films")
    out_dir.mkdir(exist_ok=True)
    (out_dir / "trip.plan.json").write_text(
        json.dumps({"parts": [{"start": 0, "end": 4}]})
    )
    manager, _ = film_manager(
        tmp_path, FakeProc(["Plan saved: trip.plan.json", "Parts: 1"])
    )
    manager.start_film(film_request(tmp_path, plan_only=True, overwrite=True))
    final = wait_done(manager)
    assert final["result"]["film_name"] is None and final["result"]["parts"] == 1
    assert final["stage"] == "done"


def test_from_plan_argv_and_stage(tmp_path):
    out_dir = tmp_path.parent / (tmp_path.name + "_films")
    out_dir.mkdir(exist_ok=True)
    (out_dir / "a.plan.json").write_text(
        json.dumps({"parts": [{"start": 0, "end": 4}]})
    )
    manager, launcher = film_manager(tmp_path, FakeProc(["Film written: x"], hang=True))
    job = manager.start_film(
        validate_film_request({"name": "n.mp4", "from_plan": "a.plan.json"}, out_dir)
    )
    argv = launcher.calls[0][0]
    assert argv[argv.index("--plan") + 1] == str(out_dir / "a.plan.json")
    assert "--scenario-file" not in argv and job["stage"] == "rendering"
    manager.cancel()


def test_film_usage_limit_and_failure(tmp_path):
    manager, _ = film_manager(
        tmp_path,
        FakeProc(["ERROR: Claude usage limit reached while planning."], code=2),
    )
    manager.start_film(film_request(tmp_path))
    assert wait_done(manager)["state"] == "stopped_usage_limit"
    manager, _ = film_manager(
        tmp_path, FakeProc(["ERROR: ffmpeg failed (exit 1): boom"], code=1)
    )
    manager.start_film(film_request(tmp_path))
    final = wait_done(manager)
    assert (
        final["state"] == "failed"
        and final["message"] == "ffmpeg failed (exit 1): boom"
    )
    assert final["result"] is None


def test_film_needs_analyzed_videos(tmp_path):
    manager, launcher = film_manager(tmp_path, FakeProc([]), analyzed=())
    with pytest.raises(RequestError) as info:
        manager.start_film(film_request(tmp_path))
    assert "Analyze first" in str(info.value) and launcher.calls == []


def test_existing_outputs_need_confirmation(tmp_path):
    out_dir = tmp_path.parent / (tmp_path.name + "_films")
    out_dir.mkdir(exist_ok=True)
    (out_dir / "trip.mp4").write_bytes(b"x")
    (out_dir / "trip.plan.json").write_text("{}")
    manager, launcher = film_manager(tmp_path, FakeProc([]))
    with pytest.raises(ExistsError) as info:
        manager.start_film(film_request(tmp_path))
    assert (
        set(info.value.names) == {"trip.mp4", "trip.plan.json"} and launcher.calls == []
    )
    manager.start_film(film_request(tmp_path, overwrite=True))
    wait_done(manager)


def test_plan_only_ignores_an_existing_film(tmp_path):
    out_dir = tmp_path.parent / (tmp_path.name + "_films")
    out_dir.mkdir(exist_ok=True)
    (out_dir / "trip.mp4").write_bytes(b"x")
    manager, _ = film_manager(tmp_path, FakeProc([]))
    manager.start_film(film_request(tmp_path, plan_only=True))
    wait_done(manager)


def test_scenario_never_logged_above_debug(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    manager, _ = film_manager(tmp_path, FakeProc(["INFO: x"]))
    manager.start_film(film_request(tmp_path, scenario="TOP SECRET SCENARIO"))
    wait_done(manager)
    assert "TOP SECRET" not in caplog.text


def test_temp_files_removed_even_when_the_launcher_fails(tmp_path):
    before = {p for p in Path(os.environ.get("TMPDIR", "/tmp")).glob("vl_web_*")}
    launcher = FakeLauncher(error=OSError("boom"))
    manager = make_manager(tmp_path, launcher, analyzed=(1,))
    manager.start_film(film_request(tmp_path))
    after = {p for p in Path(os.environ.get("TMPDIR", "/tmp")).glob("vl_web_*")}
    assert after <= before


# --- clip export ------------------------------------------------------------------


def write_plan_file(out_dir, name="trip.plan.json", count=3):
    out_dir.mkdir(exist_ok=True)
    parts = [
        {"source": f"/src/v{i}.mov", "start": 0.0, "end": 2.0 + i, "reason": f"r{i}"}
        for i in range(1, count + 1)
    ]
    (out_dir / name).write_text(
        json.dumps(
            {
                "version": 1,
                "scenario": "s",
                "target_seconds": 20,
                "max_parts": 12,
                "title": "T",
                "parts": parts,
            }
        )
    )
    return out_dir / name


def films_dir(tmp_path):
    return tmp_path.parent / (tmp_path.name + "_films")


def clip_body(tmp_path, **kw):
    body = {"plan_name": "trip.plan.json", "folder": "trip-clips"}
    body.update(kw)
    return body


def clip_request(tmp_path, **kw):
    out = films_dir(tmp_path)
    write_plan_file(out)
    return validate_clip_request(clip_body(tmp_path, **kw), out, tmp_path)


def test_clip_request_defaults_and_relative_folder_under_the_output_folder(tmp_path):
    req = clip_request(tmp_path)
    assert req.plan_name == "trip.plan.json" and req.overwrite is False
    assert req.folder == (films_dir(tmp_path) / "trip-clips").resolve()


def test_clip_request_absolute_folder_used_as_typed(tmp_path):
    target = tmp_path.parent / "elsewhere" / "clips"
    assert clip_request(tmp_path, folder=str(target)).folder == target.resolve()


def test_clip_request_nested_relative_folder(tmp_path):
    req = clip_request(tmp_path, folder="a/b/")
    assert req.folder == (films_dir(tmp_path) / "a" / "b").resolve()


@pytest.mark.parametrize(
    "folder",
    [
        "",
        "   ",
        None,
        5,
        "x" * 301,
        "a\\b",
        "a\x00b",
        "~/clips",
        "../up",
        "a/../b",
        ".hidden",
        "a//b",
        "a/.b",
    ],
)
def test_bad_clip_folders(tmp_path, folder):
    with pytest.raises(RequestError) as info:
        clip_request(tmp_path, folder=folder)
    assert info.value.field == "folder"


def test_clip_folder_length_boundary(tmp_path):
    assert clip_request(tmp_path, folder="x" * 300)


@pytest.mark.parametrize("where", ["same", "inside", "contains"])
def test_clip_folder_related_to_the_source_folder_is_refused(tmp_path, where):
    typed = {
        "same": str(tmp_path),
        "inside": str(tmp_path / "clips"),
        "contains": str(tmp_path.parent),
    }[where]
    with pytest.raises(RequestError) as info:
        clip_request(tmp_path, folder=typed)
    assert info.value.field == "folder"


def test_clip_folder_symlinked_into_the_source_folder_is_refused(tmp_path):
    out = films_dir(tmp_path)
    write_plan_file(out)
    (out / "sneaky").symlink_to(tmp_path)
    with pytest.raises(RequestError) as info:
        validate_clip_request(clip_body(tmp_path, folder="sneaky/inner"), out, tmp_path)
    assert info.value.field == "folder"


@pytest.mark.parametrize(
    "name",
    [None, 5, "", "a/b.plan.json", "../x.plan.json", "x.json", "missing.plan.json"],
)
def test_bad_clip_plan_names(tmp_path, name):
    with pytest.raises(RequestError) as info:
        clip_request(tmp_path, plan_name=name)
    assert info.value.field == "plan_name"


@pytest.mark.parametrize("value", ["yes", 1, None])
def test_clip_overwrite_must_be_boolean(tmp_path, value):
    with pytest.raises(RequestError) as info:
        clip_request(tmp_path, overwrite=value)
    assert info.value.field == "overwrite"


def clips_manager(tmp_path, proc, **kw):
    launcher = FakeLauncher(proc)
    return make_manager(tmp_path, launcher, analyzed=(1,), **kw), launcher


def test_clips_argv_has_plan_folder_and_source_folder(tmp_path):
    req = clip_request(tmp_path)
    manager, launcher = clips_manager(tmp_path, FakeProc([]))
    job = manager.start_clips(req)
    wait_done(manager)
    argv = launcher.calls[0][0]
    assert argv[1:3] == ["-m", "scanner.film.clips_cli"]
    assert argv[argv.index("--plan") + 1] == str(films_dir(tmp_path) / "trip.plan.json")
    assert argv[argv.index("--output-dir") + 1] == str(req.folder)
    assert argv[argv.index("--folder") + 1] == str(tmp_path.resolve())
    assert (
        "--force" not in argv and job["kind"] == "clips" and job["stage"] == "cutting"
    )
    assert job["progress"] == {"done": 0, "total": 3}


def test_clips_force_flag(tmp_path):
    manager, launcher = clips_manager(tmp_path, FakeProc([]))
    manager.start_clips(clip_request(tmp_path, overwrite=True))
    wait_done(manager)
    assert "--force" in launcher.calls[0][0]


def full_run_lines(names, folder):
    lines = []
    for i, name in enumerate(names, start=1):
        lines += [f"Clip {i}/{len(names)}: {name}", f"Written: {name}"]
    lines.append(
        f"Clips: {len(names)} of {len(names)} | Length: 12.0s | Folder: {folder}"
    )
    return lines


CLIP_NAMES = ["01_v1.mp4", "02_v2.mp4", "03_v3.mp4"]


def test_clips_success_result_lists_every_clip(tmp_path):
    req = clip_request(tmp_path)
    proc = FakeProc(full_run_lines(CLIP_NAMES, req.folder))
    manager, _ = clips_manager(tmp_path, proc)
    manager.start_clips(req)
    final = wait_done(manager)
    assert final["state"] == "succeeded" and final["stage"] == "done"
    assert final["progress"] == {"done": 3, "total": 3}
    result = final["result"]
    assert result["folder"] == str(req.folder) and result["incomplete"] is False
    assert result["total_seconds"] == 12.0
    assert [c["name"] for c in result["clips"]] == CLIP_NAMES
    first = result["clips"][0]
    assert first == {
        "number": 1,
        "name": "01_v1.mp4",
        "source": "v1.mov",
        "start": 0.0,
        "end": 3.0,
        "length": 3.0,
        "reason": "r1",
        "state": "done",
        "error": None,
    }


def test_clips_progress_is_visible_while_running(tmp_path):
    req = clip_request(tmp_path)
    seen = []

    class Watching(FakeProc):
        def _read(self):
            yield "Clip 1/3: 01_v1.mp4"
            yield "Written: 01_v1.mp4"
            yield "Clip 2/3: 02_v2.mp4"
            seen.append(manager.current()["progress"])
            self._stop.wait(5)

    manager, _ = clips_manager(tmp_path, Watching([], hang=True))
    manager.start_clips(req)
    for _ in range(100):
        if seen:
            break
        threading.Event().wait(0.01)
    manager.cancel()
    assert seen == [{"done": 1, "total": 3}]


def test_some_clips_failed_ends_incomplete_with_the_reasons(tmp_path):
    req = clip_request(tmp_path)
    lines = [
        "Clip 1/3: 01_v1.mp4",
        "Written: 01_v1.mp4",
        "Clip 2/3: 02_v2.mp4",
        "ERROR: Clip 2 (v2.mov): ffmpeg failed (exit 1): boom",
        "Clip 3/3: 03_v3.mp4",
        "Written: 03_v3.mp4",
        f"Clips: 2 of 3 | Length: 8.0s | Folder: {req.folder}",
    ]
    manager, _ = clips_manager(tmp_path, FakeProc(lines, code=1))
    manager.start_clips(req)
    final = wait_done(manager)
    assert final["state"] == "incomplete" and "2 of 3 clips written" in final["message"]
    states = [c["state"] for c in final["result"]["clips"]]
    assert states == ["done", "failed", "done"]
    assert final["result"]["clips"][1]["error"] == "ffmpeg failed (exit 1): boom"
    assert (
        final["result"]["incomplete"] is True
        and final["result"]["total_seconds"] == 8.0
    )
    assert final["progress"] == {"done": 3, "total": 3}


def test_all_clips_failed_ends_failed(tmp_path):
    req = clip_request(tmp_path)
    lines = [
        f"ERROR: Clip {i} (v{i}.mov): Cannot read v{i}.mov: gone" for i in (1, 2, 3)
    ]
    manager, _ = clips_manager(tmp_path, FakeProc(lines, code=1))
    manager.start_clips(req)
    final = wait_done(manager)
    assert final["state"] == "failed" and final["result"]["incomplete"] is False


def test_command_refusal_ends_failed_with_its_message(tmp_path):
    req = clip_request(tmp_path)
    proc = FakeProc(
        ["ERROR: ffmpeg not found. Install ffmpeg and make sure it is on PATH."], code=1
    )
    manager, _ = clips_manager(tmp_path, proc)
    manager.start_clips(req)
    final = wait_done(manager)
    assert final["state"] == "failed" and final["message"].startswith(
        "ffmpeg not found"
    )
    assert final["result"]["clips"][0]["state"] == "waiting"


def test_cancel_interrupts_first_and_unfinished_clips_stay_waiting(tmp_path):
    req = clip_request(tmp_path)
    proc = FakeProc(
        ["Clip 1/3: 01_v1.mp4", "Written: 01_v1.mp4", "Clip 2/3: 02_v2.mp4"], hang=True
    )
    manager, _ = clips_manager(tmp_path, proc)
    manager.start_clips(req)
    for _ in range(100):
        if manager.current()["progress"]["done"] == 1:
            break
        threading.Event().wait(0.01)
    final = manager.cancel()
    assert proc.signals == ["interrupt"] and final["state"] == "cancelled"
    assert [c["state"] for c in final["result"]["clips"]] == [
        "done",
        "waiting",
        "waiting",
    ]


def test_existing_outputs_need_confirmation_and_nothing_starts(tmp_path):
    req = clip_request(tmp_path)
    req.folder.mkdir(parents=True)
    (req.folder / "01_v1.mp4").write_bytes(b"x")
    (req.folder / "clips.txt").write_text("x")
    manager, launcher = clips_manager(tmp_path, FakeProc([]))
    with pytest.raises(ExistsError) as info:
        manager.start_clips(req)
    assert info.value.names == ["01_v1.mp4", "clips.txt"] and launcher.calls == []
    manager.start_clips(clip_request(tmp_path, overwrite=True))
    wait_done(manager)


def test_unreadable_plan_is_a_plan_name_error(tmp_path):
    req = clip_request(tmp_path)
    (films_dir(tmp_path) / "trip.plan.json").write_text("{broken")
    manager, launcher = clips_manager(tmp_path, FakeProc([]))
    with pytest.raises(RequestError) as info:
        manager.start_clips(req)
    assert info.value.field == "plan_name" and launcher.calls == []


def test_second_job_refused_while_clips_run(tmp_path):
    req = clip_request(tmp_path)
    manager, _ = clips_manager(tmp_path, FakeProc([], hang=True))
    first = manager.start_clips(req)
    with pytest.raises(JobBusyError) as info:
        manager.start_clips(req)
    assert info.value.job["id"] == first["id"]
    manager.cancel()

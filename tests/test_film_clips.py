from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scanner.film.clips import (
    CLIP_DONE,
    CLIP_FAILED,
    CLIP_WAITING,
    ClipExportError,
    ClipsExistError,
    build_clip_argv,
    clip_list_text,
    clip_name,
    existing_outputs,
    export_clips,
    plan_clips,
    write_clip_list,
)
from scanner.film.models import EditPlan, Part
from scanner.models import RenderInfo


def info(duration=60.0, rotation=0, audio=True, width=1920, height=1080):
    return RenderInfo(duration, width, height, rotation, audio, False)


def make_plan(*specs):
    """specs: (name, start, end[, reason])."""
    parts = [
        Part(Path("/src") / s[0], s[1], s[2], s[3] if len(s) > 3 else "") for s in specs
    ]
    return EditPlan("s", 30.0, max(len(parts), 1), "t", parts)


class FakeFfmpeg:
    """Creates the output file like ffmpeg does; can fail chosen clips."""

    def __init__(self, fail=(), code=1, exc=None):
        self.fail, self.code, self.exc = set(fail), code, exc
        self.calls: list[list[str]] = []

    def __call__(self, argv, timeout):
        self.calls.append(argv)
        if self.exc is not None:
            Path(argv[-1]).write_bytes(b"half")
            raise self.exc
        name = Path(argv[-1]).name.removesuffix(".partial.mp4")
        if name in self.fail:
            return subprocess.CompletedProcess(argv, self.code, "", "boom " * 100)
        Path(argv[-1]).write_bytes(b"clip")
        return subprocess.CompletedProcess(argv, 0, "", "")


class FakeProbe:
    """Sources report *source_info*; written clips report the length their name was cut to."""

    def __init__(self, lengths, infos=None, bad=()):
        self.lengths, self.infos, self.bad = lengths, infos or {}, set(bad)

    def __call__(self, path):
        path = Path(path)
        if path.name.endswith(".partial.mp4"):
            return info(self.lengths[path.name.removesuffix(".partial.mp4")])
        if path.name in self.bad:
            raise RuntimeError("cannot open")
        return self.infos.get(path.name, info())


def probe_for(plan, **kw):
    lengths = {c.name: c.length for c in plan_clips(plan)}
    return FakeProbe(lengths, **kw)


# --- naming (T003) -------------------------------------------------------------


def test_names_are_zero_padded_and_sort_in_plan_order():
    names = [clip_name(i, 12, Path(f"/s/v{i}.MOV")) for i in range(1, 13)]
    assert names[0] == "01_v1.mp4" and names[11] == "12_v12.mp4"
    assert names == sorted(names)


def test_three_digits_for_a_hundred_parts():
    assert clip_name(7, 100, Path("/s/a.mp4")) == "007_a.mp4"
    assert clip_name(100, 100, Path("/s/a.mp4")) == "100_a.mp4"


def test_unsafe_characters_in_the_stem_are_replaced_and_long_stems_cut():
    assert clip_name(1, 2, Path("/s/my video (1)/ü.mp4")) == "01__.mp4"
    assert clip_name(2, 2, Path("/s/a b&c.mp4")) == "02_a_b_c.mp4"
    long = clip_name(1, 1, Path("/s/" + "x" * 200 + ".mp4"))
    assert long == "01_" + "x" * 60 + ".mp4"


def test_empty_stem_gets_a_placeholder():
    assert clip_name(1, 1, Path("/s/...")) == "01_clip.mp4"
    assert clip_name(2, 2, Path("/s/.hidden.mp4")) == "02_hidden.mp4"


def test_same_source_twice_gives_different_names():
    plan = make_plan(("a.mp4", 0, 2), ("a.mp4", 5, 7))
    names = [c.name for c in plan_clips(plan)]
    assert names == ["01_a.mp4", "02_a.mp4"]


def test_plan_clips_carry_the_part_fields():
    clip = plan_clips(make_plan(("a.mp4", 1.0, 4.5, "why")))[0]
    assert (clip.number, clip.start, clip.end, clip.reason, clip.length) == (
        1,
        1.0,
        4.5,
        "why",
        3.5,
    )
    assert clip.state == CLIP_WAITING and clip.error is None


# --- argv ----------------------------------------------------------------------


def test_argv_cuts_accurately_to_the_canvas():
    clip = plan_clips(make_plan(("a.mp4", 2.5, 6.0)))[0]
    argv = build_clip_argv(clip, (1080, 1920), True, Path("/o/x.partial.mp4"))
    assert argv[argv.index("-ss") + 1] == "2.500"
    assert argv[argv.index("-i") + 1] == "/src/a.mp4"
    assert (
        "scale=1080:1920" in argv[argv.index("-vf") + 1]
        and "fps=30" in argv[argv.index("-vf") + 1]
    )
    assert argv[-1] == "/o/x.partial.mp4" and "anullsrc" not in " ".join(argv)
    assert argv.count("-t") == 2 and "3.500" in argv


def test_argv_adds_silence_when_the_source_has_no_audio():
    clip = plan_clips(make_plan(("a.mp4", 0, 2)))[0]
    argv = build_clip_argv(clip, (1920, 1080), False, Path("/o/x.partial.mp4"))
    assert any("anullsrc" in a for a in argv) and argv[argv.index("-map", 3) + 1] in (
        "0:v:0",
        "1:a:0",
    )
    assert "1:a:0" in argv


# --- export (T005) --------------------------------------------------------------


def run(plan, folder, runner=None, probe=None, **kw):
    return export_clips(
        plan,
        folder,
        runner=runner or FakeFfmpeg(),
        probe=probe or probe_for(plan),
        **kw,
    )


def test_all_clips_written_and_no_partial_left(tmp_path):
    plan = make_plan(("a.mp4", 0, 3), ("b.mp4", 5, 9))
    outcome = run(plan, tmp_path / "out")
    folder = tmp_path / "out"
    assert sorted(p.name for p in folder.iterdir()) == [
        "01_a.mp4",
        "02_b.mp4",
        "clips.txt",
    ]
    assert [c.state for c in outcome.clips] == [CLIP_DONE, CLIP_DONE]
    assert outcome.total_seconds == pytest.approx(7.0) and not outcome.failed


def test_callbacks_report_progress_in_order(tmp_path):
    plan = make_plan(("a.mp4", 0, 3), ("b.mp4", 5, 9))
    events = []
    run(
        plan,
        tmp_path,
        on_start=lambda c, n: events.append(("start", c.number, n)),
        on_written=lambda c: events.append(("written", c.number)),
    )
    assert events == [("start", 1, 2), ("written", 1), ("start", 2, 2), ("written", 2)]


def test_a_failing_clip_is_reported_and_the_others_are_written(tmp_path):
    plan = make_plan(("a.mp4", 0, 3), ("b.mp4", 0, 3), ("c.mp4", 0, 3))
    failed = []
    outcome = run(
        plan, tmp_path, runner=FakeFfmpeg(fail=["02_b.mp4"]), on_failure=failed.append
    )
    assert [c.state for c in outcome.clips] == [CLIP_DONE, CLIP_FAILED, CLIP_DONE]
    assert (
        "ffmpeg failed (exit 1)" in outcome.clips[1].error
        and len(outcome.clips[1].error) < 400
    )
    assert [c.number for c in failed] == [2]
    assert not (tmp_path / "02_b.mp4").exists() and not list(
        tmp_path.glob("*.partial*")
    )


def test_unreadable_source_fails_only_its_parts_and_is_left_out_of_the_canvas(tmp_path):
    plan = make_plan(("a.mp4", 0, 3), ("gone.mp4", 0, 3), ("gone.mp4", 5, 8))
    runner = FakeFfmpeg()
    outcome = run(
        plan, tmp_path, runner=runner, probe=probe_for(plan, bad=["gone.mp4"])
    )
    assert [c.state for c in outcome.clips] == [CLIP_DONE, CLIP_FAILED, CLIP_FAILED]
    assert "Cannot read gone.mp4" in outcome.clips[1].error
    assert len(runner.calls) == 1


def test_every_source_unreadable_writes_nothing(tmp_path):
    plan = make_plan(("gone.mp4", 0, 3))
    runner = FakeFfmpeg()
    outcome = run(
        plan, tmp_path / "o", runner=runner, probe=probe_for(plan, bad=["gone.mp4"])
    )
    assert outcome.written == [] and runner.calls == []
    assert not (tmp_path / "o" / "clips.txt").exists()


def test_canvas_follows_the_upright_parts(tmp_path):
    plan = make_plan(("p.mov", 0, 5), ("p.mov", 6, 10), ("l.mp4", 0, 2))
    runner = FakeFfmpeg()
    run(
        plan,
        tmp_path,
        runner=runner,
        probe=probe_for(plan, infos={"p.mov": info(rotation=90)}),
    )
    assert all("scale=1080:1920" in " ".join(call) for call in runner.calls)


def test_wrong_length_fails_the_clip(tmp_path):
    plan = make_plan(("a.mp4", 0, 3))
    probe = FakeProbe({"01_a.mp4": 3.5})
    outcome = run(plan, tmp_path, probe=probe)
    assert (
        outcome.clips[0].state == CLIP_FAILED
        and "expected 3.0s" in outcome.clips[0].error
    )
    assert not list(tmp_path.glob("*.mp4"))


def test_length_within_the_tolerance_is_accepted(tmp_path):
    plan = make_plan(("a.mp4", 0, 3))
    outcome = run(plan, tmp_path, probe=FakeProbe({"01_a.mp4": 3.15}))
    assert outcome.clips[0].state == CLIP_DONE


def test_timeout_and_missing_ffmpeg_fail_the_clip_and_remove_the_partial(tmp_path):
    plan = make_plan(("a.mp4", 0, 3))
    timeout = FakeFfmpeg(exc=subprocess.TimeoutExpired("ffmpeg", 1))
    assert "did not finish" in run(plan, tmp_path, runner=timeout).clips[0].error
    assert not list(tmp_path.glob("*.partial*"))
    missing = FakeFfmpeg(exc=FileNotFoundError("ffmpeg"))
    assert "Could not run ffmpeg" in run(plan, tmp_path, runner=missing).clips[0].error
    assert not list(tmp_path.glob("*.partial*"))


def test_interrupt_removes_the_partial_and_lists_finished_clips(tmp_path):
    plan = make_plan(("a.mp4", 0, 3), ("b.mp4", 0, 3))
    ffmpeg = FakeFfmpeg()

    def runner(argv, timeout):
        if "02_b" in argv[-1]:
            Path(argv[-1]).write_bytes(b"half")
            raise KeyboardInterrupt
        return ffmpeg(argv, timeout)

    with pytest.raises(KeyboardInterrupt):
        run(plan, tmp_path, runner=runner)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["01_a.mp4", "clips.txt"]
    assert "02_b" not in (tmp_path / "clips.txt").read_text()


def test_existing_files_are_refused_without_force(tmp_path):
    plan = make_plan(("a.mp4", 0, 3))
    (tmp_path / "01_a.mp4").write_bytes(b"old")
    (tmp_path / "clips.txt").write_text("old")
    runner = FakeFfmpeg()
    with pytest.raises(ClipsExistError) as info_:
        run(plan, tmp_path, runner=runner)
    assert info_.value.names == ["01_a.mp4", "clips.txt"]
    assert (tmp_path / "01_a.mp4").read_bytes() == b"old" and runner.calls == []


def test_force_replaces_only_its_own_files(tmp_path):
    plan = make_plan(("a.mp4", 0, 3))
    (tmp_path / "01_a.mp4").write_bytes(b"old")
    (tmp_path / "keep.txt").write_text("mine")
    run(plan, tmp_path, force=True)
    assert (tmp_path / "01_a.mp4").read_bytes() == b"clip"
    assert (tmp_path / "keep.txt").read_text() == "mine"


def test_existing_outputs_lists_only_what_would_be_written(tmp_path):
    clips = plan_clips(make_plan(("a.mp4", 0, 3)))
    (tmp_path / "other.mp4").write_bytes(b"x")
    assert existing_outputs(clips, tmp_path) == []
    (tmp_path / "clips.txt").write_text("x")
    assert existing_outputs(clips, tmp_path) == ["clips.txt"]


def test_folder_that_cannot_be_created_is_a_clear_error(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    plan = make_plan(("a.mp4", 0, 3))
    with pytest.raises(ClipExportError, match="Cannot create the folder"):
        run(plan, blocker / "sub")


def test_disk_full_while_writing_marks_the_clip_failed(tmp_path, monkeypatch):
    plan = make_plan(("a.mp4", 0, 3), ("b.mp4", 0, 3))

    def full(src, dst):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("scanner.film.clips.os.replace", full)
    outcome = run(plan, tmp_path)
    assert [c.state for c in outcome.clips] == [CLIP_FAILED, CLIP_FAILED]
    assert "No space left" in outcome.clips[0].error
    assert not list(tmp_path.iterdir())


# --- list file (T014) ------------------------------------------------------------


def test_list_has_one_line_per_clip_in_plan_order_with_a_single_line_reason(tmp_path):
    plan = make_plan(
        ("a.mp4", 0, 3, "Opening\nscene | wide"), ("b.mp4", 5.25, 9, "ü reason")
    )
    run(plan, tmp_path)
    lines = (tmp_path / "clips.txt").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "01_a.mp4 | a.mp4 | 0.0s | 3.0s | 3.0s | Opening scene / wide"
    assert lines[1].startswith("02_b.mp4 | b.mp4 | 5.2s | 9.0s | 3.8s | ü reason")
    assert len(lines) == 2


def test_list_mentions_only_clips_that_exist(tmp_path):
    plan = make_plan(("a.mp4", 0, 3), ("b.mp4", 0, 3), ("c.mp4", 0, 3))
    run(plan, tmp_path, runner=FakeFfmpeg(fail=["02_b.mp4"]))
    text = (tmp_path / "clips.txt").read_text()
    assert "01_a.mp4" in text and "03_c.mp4" in text and "02_b" not in text


def test_list_is_not_written_when_nothing_was_made(tmp_path):
    clips = plan_clips(make_plan(("a.mp4", 0, 3)))
    assert clip_list_text(clips) == "" and write_clip_list(tmp_path, clips) is False
    assert not (tmp_path / "clips.txt").exists()


def test_list_write_leaves_no_temporary_file(tmp_path):
    clips = plan_clips(make_plan(("a.mp4", 0, 3)))
    clips[0].state = CLIP_DONE
    assert write_clip_list(tmp_path, clips) is True
    assert [p.name for p in tmp_path.iterdir()] == ["clips.txt"]


def test_a_list_write_failure_does_not_lose_the_export(tmp_path, monkeypatch, caplog):
    plan = make_plan(("a.mp4", 0, 3))
    real = Path.write_text

    def boom(self, *a, **k):
        if self.name.endswith(".partial") and "clips" in self.name:
            raise OSError("disk")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "write_text", boom)
    outcome = run(plan, tmp_path)
    assert (
        outcome.clips[0].state == CLIP_DONE
        and "Could not write clips.txt" in caplog.text
    )

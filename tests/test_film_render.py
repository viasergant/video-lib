from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import pytest

from scanner.errors import RenderError
from scanner.film.models import EditPlan, Part
from scanner.film.render import build_argv, choose_canvas, render_film
from scanner.models import RenderInfo

A = Path("/v/a.mov")
B = Path("/v/b.mp4")


def info(**kwargs):
    base = {
        "duration_seconds": 60.0,
        "width": 1920,
        "height": 1080,
        "rotation": 0,
        "has_audio": True,
        "hdr": False,
    }
    base.update(kwargs)
    return RenderInfo(**base)


def make_plan(parts=None):
    parts = parts or [Part(A, 1.0, 5.0), Part(B, 10.0, 12.0), Part(A, 20.0, 24.0)]
    return EditPlan("s", 10.0, 10, "t", parts)


class FakeProbe:
    def __init__(self, infos, film_info=None):
        self.infos = infos
        self.film_info = film_info
        self.calls: list[Path] = []

    def __call__(self, path):
        self.calls.append(path)
        if path.name.endswith(".partial.mp4"):
            if self.film_info is None:
                raise RuntimeError("unreadable")
            return self.film_info
        if path not in self.infos:
            raise RuntimeError(f"ffprobe failed for {path}")
        return self.infos[path]


class FakeRunner:
    def __init__(self, returncode=0, error=None, write=True):
        self.returncode, self.error, self.write = returncode, error, write
        self.argv: list[str] = []
        self.timeout = None

    def __call__(self, argv, timeout):
        self.argv, self.timeout = argv, timeout
        if self.write:
            Path(argv[-1]).write_bytes(b"film")
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(
            argv, self.returncode, "", "bad thing happened"
        )


def good_probe(film_duration=10.0, **film):
    return FakeProbe(
        {A: info(), B: info(has_audio=False)},
        info(duration_seconds=film_duration, **film),
    )


def graph(argv):
    return argv[argv.index("-filter_complex") + 1]


def test_argv_follows_contract(tmp_path):
    out = tmp_path / "f.mp4"
    runner = FakeRunner()
    render_film(make_plan(), out, runner, good_probe())
    argv = runner.argv
    assert argv[:6] == ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss"]
    assert argv[5:11] == ["-ss", "1.000", "-t", "4.000", "-i", str(A)]
    assert argv.count("-i") == 4  # three parts + one silent source
    assert "anullsrc=r=48000:cl=stereo" in argv
    assert argv[-1] == f"{out}.partial.mp4"
    assert all(isinstance(a, str) for a in argv)
    for flag, value in (
        ("-c:v", "libx264"),
        ("-crf", "20"),
        ("-c:a", "aac"),
        ("-b:a", "160k"),
    ):
        assert argv[argv.index(flag) + 1] == value
    assert "+faststart" in argv


def test_graph_resets_timestamps_and_concats():
    plan = make_plan()
    argv = build_argv(plan, {A: info(), B: info()}, Path("/o/x.partial.mp4"))
    g = graph(argv)
    for token in (
        "trim=duration=4.000",
        "atrim=",
        "setpts=PTS-STARTPTS",
        "asetpts=PTS-STARTPTS",
        "scale=1920:1080:force_original_aspect_ratio=decrease",
        "pad=1920:1080",
        "fps=30",
        "aresample=48000",
        "concat=n=3:v=1:a=1[v][a]",
    ):
        assert token in g
    assert g.count("trim=duration") == 6  # video and audio for each of 3 parts


def test_part_without_audio_uses_silent_source():
    plan = make_plan([Part(B, 0.0, 2.0)])
    argv = build_argv(plan, {B: info(has_audio=False)}, Path("/o/x.partial.mp4"))
    assert "[1:a]atrim=duration=2.000" in graph(argv)


@pytest.mark.parametrize(
    "rotation,expected",
    [(270, (1080, 1920)), (90, (1080, 1920)), (0, (1920, 1080)), (180, (1920, 1080))],
)
def test_canvas_follows_majority_orientation(rotation, expected):
    plan = make_plan([Part(A, 0.0, 6.0), Part(B, 0.0, 4.0)])
    infos = {A: info(rotation=rotation), B: info()}
    assert choose_canvas(plan, infos) == expected


def test_canvas_is_landscape_when_upright_is_not_the_majority():
    plan = make_plan([Part(A, 0.0, 4.0), Part(B, 0.0, 6.0)])
    assert choose_canvas(plan, {A: info(rotation=270), B: info()}) == (1920, 1080)


def test_success_renames_and_leaves_no_partial(tmp_path):
    out = tmp_path / "f.mp4"
    length = render_film(make_plan(), out, FakeRunner(), good_probe(10.3))
    assert out.read_bytes() == b"film" and length == 10.3
    assert [p.name for p in tmp_path.iterdir()] == ["f.mp4"]


def test_runs_with_render_timeout(tmp_path):
    from scanner.config import FILM_RENDER_TIMEOUT_S

    runner = FakeRunner()
    render_film(make_plan(), tmp_path / "f.mp4", runner, good_probe())
    assert runner.timeout == FILM_RENDER_TIMEOUT_S


def test_duration_mismatch_raises_and_cleans_up(tmp_path):
    out = tmp_path / "f.mp4"
    with pytest.raises(RenderError, match="expected 10.0s"):
        render_film(make_plan(), out, FakeRunner(), good_probe(12.0))
    assert list(tmp_path.iterdir()) == []


def test_missing_audio_in_result_raises(tmp_path):
    with pytest.raises(RenderError, match="sound"):
        render_film(
            make_plan(), tmp_path / "f.mp4", FakeRunner(), good_probe(has_audio=False)
        )
    assert list(tmp_path.iterdir()) == []


def test_nonzero_exit_raises_with_stderr_tail(tmp_path):
    with pytest.raises(RenderError, match="bad thing happened"):
        render_film(
            make_plan(), tmp_path / "f.mp4", FakeRunner(returncode=1), good_probe()
        )
    assert list(tmp_path.iterdir()) == []


def test_timeout_raises(tmp_path):
    runner = FakeRunner(error=subprocess.TimeoutExpired("ffmpeg", 1))
    with pytest.raises(RenderError, match="did not finish"):
        render_film(make_plan(), tmp_path / "f.mp4", runner, good_probe())
    assert list(tmp_path.iterdir()) == []


def test_missing_ffmpeg_raises(tmp_path):
    runner = FakeRunner(error=FileNotFoundError("ffmpeg"), write=False)
    with pytest.raises(RenderError, match="Could not run ffmpeg"):
        render_film(make_plan(), tmp_path / "f.mp4", runner, good_probe())


def test_keyboard_interrupt_leaves_no_file(tmp_path):
    runner = FakeRunner(error=KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        render_film(make_plan(), tmp_path / "f.mp4", runner, good_probe())
    assert list(tmp_path.iterdir()) == []


def test_existing_output_survives_a_failed_run(tmp_path):
    out = tmp_path / "f.mp4"
    out.write_bytes(b"old")
    with pytest.raises(RenderError):
        render_film(make_plan(), out, FakeRunner(returncode=1), good_probe())
    assert out.read_bytes() == b"old"


def test_unprobeable_source_raises_before_ffmpeg(tmp_path):
    runner = FakeRunner()
    with pytest.raises(RenderError, match="a.mov"):
        render_film(make_plan(), tmp_path / "f.mp4", runner, FakeProbe({}))
    assert runner.argv == []


def test_hdr_source_logs_warning(tmp_path, caplog):
    caplog.set_level(logging.WARNING)
    probe = FakeProbe({A: info(hdr=True), B: info()}, info(duration_seconds=10.0))
    render_film(make_plan(), tmp_path / "f.mp4", FakeRunner(), probe)
    assert "a.mov looks like HDR" in caplog.text


def test_each_source_probed_once_and_never_written(tmp_path):
    probe = good_probe()
    render_film(make_plan(), tmp_path / "f.mp4", FakeRunner(), probe)
    assert probe.calls.count(A) == 1
    argv = build_argv(make_plan(), {A: info(), B: info()}, Path("/o/x.partial.mp4"))
    assert (
        str(A) not in argv[argv.index("-filter_complex") :]
    )  # sources only appear as inputs
    assert argv[-1] != str(A) and argv[-1].endswith(".partial.mp4")


def _encoders_output(*names):
    lines = ["Encoders:", " ------"] + [f" V....D {n}  description" for n in names]
    return subprocess.CompletedProcess([], 0, "\n".join(lines), "")


def test_missing_encoders_none_missing():
    from scanner.film.render import missing_encoders

    assert (
        missing_encoders(lambda *a, **k: _encoders_output("libx264", "aac", "mpeg4"))
        == []
    )


def test_missing_encoders_reports_absent_ones():
    from scanner.film.render import missing_encoders

    assert missing_encoders(lambda *a, **k: _encoders_output("aac")) == ["libx264"]


def test_missing_encoders_when_ffmpeg_cannot_run():
    from scanner.film.render import missing_encoders

    def boom(*a, **k):
        raise FileNotFoundError("ffmpeg")

    assert missing_encoders(boom) == ["libx264", "aac"]

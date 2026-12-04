from __future__ import annotations

from pathlib import Path

from scanner.film.library import build_footage_list, load_library
from scanner.film.models import LibraryVideo
from scanner.models import Event, TranscriptSegment, VideoAnalysis
from scanner.output.sidecar import write_sidecar


def make_analysis(name, duration=20.0, events=(), transcript=(), description="A trip"):
    return VideoAnalysis(
        file=name,
        duration_seconds=duration,
        analyzed_at="2026-01-01T00:00:00Z",
        model="m",
        description=description,
        events=list(events),
        transcript=list(transcript),
    )


def add_video(folder: Path, name: str, **kwargs) -> Path:
    path = folder / name
    path.write_bytes(b"x")
    write_sidecar(path, make_analysis(name, **kwargs))
    return path


def custom(ts, text):
    return Event(ts, "00:00:00", "custom", text)


def test_loads_in_sorted_order_with_ids(tmp_path):
    add_video(tmp_path, "b.mp4")
    add_video(tmp_path, "a.MOV")
    videos, skipped = load_library(tmp_path)
    assert [v.id for v in videos] == ["v01", "v02"]
    assert [v.path.name for v in videos] == ["a.MOV", "b.mp4"]
    assert skipped == 0


def test_skips_missing_and_unreadable_sidecars(tmp_path):
    add_video(tmp_path, "a.mp4")
    (tmp_path / "no_sidecar.mp4").write_bytes(b"x")
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"x")
    Path(str(bad) + ".json").write_text("{broken", encoding="utf-8")
    videos, skipped = load_library(tmp_path)
    assert len(videos) == 1
    assert skipped == 2


def test_recursive_finds_subfolders(tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    add_video(tmp_path, "a.mp4")
    add_video(sub, "b.mp4")
    assert len(load_library(tmp_path, recursive=False)[0]) == 1
    assert len(load_library(tmp_path, recursive=True)[0]) == 2


def test_empty_library(tmp_path):
    assert load_library(tmp_path) == ([], 0)


def test_only_custom_events_become_frame_events(tmp_path):
    add_video(
        tmp_path,
        "a.mp4",
        events=[custom(3.0, "a dog"), Event(5.0, "00:00:05", "scene_change", "cut")],
        transcript=[TranscriptSegment(1.0, 2.0, "hello")],
    )
    video = load_library(tmp_path)[0][0]
    assert [e.description for e in video.frame_events] == ["a dog"]
    assert video.speech[0].text == "hello"


def make_video(index=1, frames=0, speech=0, text="x"):
    return LibraryVideo(
        id=f"v{index:02d}",
        path=Path(f"/v/{index}.mp4"),
        duration_seconds=23.14,
        description="d " * 400,
        frame_events=[custom(float(i), text * 200) for i in range(frames)],
        speech=[
            TranscriptSegment(float(i), i + 3.0, text * 200) for i in range(speech)
        ],
    )


def test_footage_format_and_truncation():
    video = make_video(frames=1, speech=1)
    text, excluded = build_footage_list([video], 60_000)
    lines = text.split("\n")
    assert lines[0] == "## v01 duration=23.1s"
    assert lines[1].startswith("Summary: ") and len(lines[1]) == len("Summary: ") + 400
    assert lines[2] == "[0s] " + "x" * 140
    assert lines[3] == "[0-3s] says: " + "x" * 120
    assert excluded == []


def test_trims_speech_then_frames_then_excludes():
    videos = [make_video(i, frames=10, speech=10) for i in range(1, 4)]
    full, _ = build_footage_list(videos, 10**6)
    assert full.count("says:") == 30 and full.count("] x") == 30

    no_exclusion, excluded = build_footage_list(videos, len(full) - 1)
    assert excluded == []
    assert no_exclusion.count("says:") == 18

    tight, excluded = build_footage_list(videos, len(no_exclusion) - 1)
    assert excluded == []
    assert tight.count("] x") == 18

    tiny, excluded = build_footage_list(videos, len(tight) // 2)
    assert len(excluded) >= 1
    assert len(tiny) <= len(tight) // 2


def test_fifty_video_library_fits_budget_or_reports_exclusions():
    videos = [make_video(i, frames=20, speech=20) for i in range(1, 51)]
    text, excluded = build_footage_list(videos, 60_000)
    assert len(text) <= 60_000
    kept = {line.split()[1] for line in text.split("\n") if line.startswith("## ")}
    assert len(kept) + len(excluded) == 50

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scanner.models import Event, TranscriptSegment, VideoAnalysis
from scanner.output.sidecar import write_sidecar
from scanner.web.library import (
    DurationCache,
    list_films,
    list_plans,
    list_videos,
    read_plan_json,
    read_sidecar_view,
)


def fake_probe(path):
    return 12.5


def make_video(folder: Path, name: str, analyzed=False, duration=33.0, size=3) -> Path:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if analyzed:
        write_sidecar(
            path,
            VideoAnalysis(
                file=name,
                duration_seconds=duration,
                analyzed_at="2026-01-01T00:00:00Z",
                model="claude-cli:sonnet",
                description="A trip",
                events=[Event(3.0, "00:00:03", "custom", "a dog")],
                transcript=[TranscriptSegment(1.0, 2.0, "hello")],
            ),
        )
    return path


def test_listing_sorted_with_ids_and_mixed_case_extensions(tmp_path):
    make_video(tmp_path, "b.mp4")
    make_video(tmp_path, "a.MOV")
    (tmp_path / "notes.txt").write_text("x")
    entries = list_videos(tmp_path, probe=fake_probe)
    assert [(e.id, e.name) for e in entries] == [("v01", "a.MOV"), ("v02", "b.mp4")]
    assert entries[0].size_bytes == 3


def test_state_and_duration_sources(tmp_path):
    make_video(tmp_path, "done.mp4", analyzed=True, duration=33.0)
    make_video(tmp_path, "todo.mp4")
    done, todo = list_videos(tmp_path, probe=fake_probe)
    assert done.analyzed and done.duration_seconds == 33.0
    assert not todo.analyzed and todo.duration_seconds == 12.5


def test_probe_failure_gives_null_duration(tmp_path):
    make_video(tmp_path, "todo.mp4")

    def broken(path):
        raise RuntimeError("ffprobe failed")

    assert list_videos(tmp_path, probe=broken)[0].duration_seconds is None


def test_probe_cache_reused_until_file_changes(tmp_path):
    video = make_video(tmp_path, "todo.mp4")
    calls = []

    def counting(path):
        calls.append(path)
        return 1.0

    cache = DurationCache()
    list_videos(tmp_path, probe=counting, cache=cache)
    list_videos(tmp_path, probe=counting, cache=cache)
    assert len(calls) == 1
    import os

    os.utime(video, (1, 1))
    list_videos(tmp_path, probe=counting, cache=cache)
    assert len(calls) == 2


def test_recursive_and_subfolder_names(tmp_path):
    make_video(tmp_path, "a.mp4")
    make_video(tmp_path, "sub/b.mp4")
    assert [e.name for e in list_videos(tmp_path, False, fake_probe)] == ["a.mp4"]
    assert [e.name for e in list_videos(tmp_path, True, fake_probe)] == [
        "a.mp4",
        "sub/b.mp4",
    ]


def test_non_latin_and_space_names(tmp_path):
    make_video(tmp_path, "відпустка 1.mp4")
    assert list_videos(tmp_path, probe=fake_probe)[0].name == "відпустка 1.mp4"


def test_empty_folder(tmp_path):
    assert list_videos(tmp_path, probe=fake_probe) == []


# --- sidecar view -----------------------------------------------------------


def test_sidecar_view_fields(tmp_path):
    video = make_video(tmp_path, "a.mp4", analyzed=True)
    view = read_sidecar_view(video)
    assert view["description"] == "A trip" and view["model"] == "claude-cli:sonnet"
    assert view["analyzed_at"] == "2026-01-01T00:00:00Z"
    assert view["events"][0]["description"] == "a dog"
    assert view["transcript"][0]["text"] == "hello"
    assert json.loads(view["raw"])["description"] == "A trip"


def test_sidecar_view_missing_and_malformed(tmp_path):
    video = make_video(tmp_path, "a.mp4")
    assert read_sidecar_view(video) is None
    Path(str(video) + ".json").write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError):
        read_sidecar_view(video)


def test_sidecar_view_raw_is_cut_when_huge(tmp_path, monkeypatch):
    video = make_video(tmp_path, "a.mp4", analyzed=True)
    monkeypatch.setattr("scanner.web.library.WEB_RAW_SIDECAR_MAX_BYTES", 50)
    view = read_sidecar_view(video)
    assert "cut" in view["raw"] and len(view["raw"]) < 150


# --- films --------------------------------------------------------------------


def test_list_films_ignores_partials_and_pairs_plans(tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"film")
    (tmp_path / "a.plan.json").write_text("{}")
    (tmp_path / "b.mp4").write_bytes(b"film")
    (tmp_path / "b.mp4.partial.mp4").write_bytes(b"x")
    films = {f["name"]: f for f in list_films(tmp_path)}
    assert set(films) == {"a.mp4", "b.mp4"}
    assert (
        films["a.mp4"]["plan_name"] == "a.plan.json"
        and films["b.mp4"]["plan_name"] is None
    )


def test_list_films_missing_dir_and_plan_reading(tmp_path):
    assert list_films(tmp_path / "nope") == []
    (tmp_path / "a.plan.json").write_text('{"version": 1}')
    assert read_plan_json(tmp_path, "a.plan.json") == {"version": 1}
    assert read_plan_json(tmp_path, "zzz.plan.json") is None
    (tmp_path / "bad.plan.json").write_text("{")
    with pytest.raises(ValueError):
        read_plan_json(tmp_path, "bad.plan.json")


def test_list_plans_includes_plans_without_a_film_and_ignores_other_files(tmp_path):
    import os

    (tmp_path / "a.plan.json").write_text("{}")
    (tmp_path / "b.plan.json").write_text("{}")
    (tmp_path / "b.mp4").write_bytes(b"x")
    (tmp_path / ".hidden.plan.json").write_text("{}")
    (tmp_path / "notes.json").write_text("{}")
    os.utime(tmp_path / "a.plan.json", (1, 1))
    assert list_plans(tmp_path) == ["b.plan.json", "a.plan.json"]
    assert list_plans(tmp_path / "missing") == []

from __future__ import annotations

from pathlib import Path

from scanner.film.models import LibraryVideo
from scanner.film.validation import Candidate, validate_parts

A = LibraryVideo("v01", Path("/v/a.mp4"), 58.2, "d")
B = LibraryVideo("v02", Path("/v/b.mp4"), 30.0, "d")
LIB = [A, B]


def run(*candidates):
    return validate_parts(list(candidates), LIB)


def test_valid_parts_pass_unchanged_in_order():
    parts, messages = run(Candidate("v02", 0, 5, "x"), Candidate("v01", 10, 20))
    assert [(p.source.name, p.start, p.end) for p in parts] == [
        ("b.mp4", 0, 5),
        ("a.mp4", 10, 20),
    ]
    assert parts[0].reason == "x"
    assert messages == []


def test_unknown_id_dropped_with_position():
    parts, messages = run(Candidate("v01", 0, 5), Candidate("v09", 0, 5))
    assert len(parts) == 1
    assert messages[0].startswith("part 2 dropped:") and "v09" in messages[0]


def test_negative_start_dropped():
    parts, messages = run(Candidate("v01", -1, 5))
    assert parts == [] and "part 1 dropped" in messages[0]


def test_end_not_after_start_dropped():
    assert run(Candidate("v01", 5, 5))[0] == []
    assert run(Candidate("v01", 6, 5))[0] == []


def test_end_past_duration_dropped_beyond_clamp():
    parts, messages = run(Candidate("v01", 50, 75.0))
    assert parts == []
    assert messages == ["part 1 dropped: ends at 75.0s but v01 is 58.2s long."]


def test_end_within_clamp_is_clamped():
    parts, messages = run(Candidate("v01", 50, 58.4))
    assert parts[0].end == 58.2
    assert messages == []


def test_start_at_or_after_duration_dropped():
    parts, _ = run(Candidate("v02", 30.0, 30.2))
    assert parts == []


def test_overlap_within_one_video_dropped():
    parts, messages = run(Candidate("v01", 0, 10), Candidate("v01", 5, 15))
    assert (
        len(parts) == 1
        and "overlaps" in messages[0]
        and messages[0].startswith("part 2")
    )


def test_touching_parts_and_other_videos_are_fine():
    parts, messages = run(
        Candidate("v01", 0, 10), Candidate("v01", 10, 15), Candidate("v02", 0, 10)
    )
    assert len(parts) == 3 and messages == []


def test_all_invalid_returns_no_parts():
    parts, messages = run(Candidate("zz", 0, 1), Candidate("v01", 9, 1))
    assert parts == [] and len(messages) == 2


# ---------------------------------------------------------------------------
# Build-time checks (plan file edited by hand)
# ---------------------------------------------------------------------------


def _build_fixture(tmp_path, *, real=58.2, sidecar=58.2):
    from scanner.film.models import EditPlan, Part
    from scanner.models import RenderInfo

    video = tmp_path / "IMG_8396.MOV"
    video.write_bytes(b"x")
    info = RenderInfo(real, 1920, 1080, 0, True, False)

    def probe(_path):
        return info

    def sidecar_duration(_path):
        return sidecar

    def plan(*parts):
        return EditPlan("s", 10.0, 10, "t", [Part(video, s, e) for s, e in parts])

    return video, probe, sidecar_duration, plan


def test_build_check_accepts_a_good_plan(tmp_path):
    from scanner.film.validation import check_plan_for_build

    _video, probe, sidecar, plan = _build_fixture(tmp_path)
    check_plan_for_build(plan((0, 5), (5, 10), (50, 58.4)), probe, sidecar)


def test_build_check_refuses_missing_source(tmp_path):
    import pytest

    from scanner.errors import PlanFileError
    from scanner.film.validation import check_plan_for_build

    video, probe, sidecar, plan = _build_fixture(tmp_path)
    built = plan((0, 5))
    video.unlink()
    with pytest.raises(PlanFileError, match=r"Part 1 \(IMG_8396.MOV\): file not found"):
        check_plan_for_build(built, probe, sidecar)


def test_build_check_refuses_end_beyond_real_duration(tmp_path):
    import pytest

    from scanner.errors import PlanFileError
    from scanner.film.validation import check_plan_for_build

    _video, probe, sidecar, plan = _build_fixture(tmp_path)
    with pytest.raises(
        PlanFileError,
        match=r"Part 2 \(IMG_8396.MOV\): ends at 75.0s but the video is 58.2s long\.",
    ):
        check_plan_for_build(plan((0, 5), (50, 75)), probe, sidecar)


def test_build_check_refuses_changed_video(tmp_path):
    import pytest

    from scanner.errors import PlanFileError
    from scanner.film.validation import check_plan_for_build

    _video, probe, sidecar, plan = _build_fixture(tmp_path, real=58.2, sidecar=57.0)
    with pytest.raises(PlanFileError, match=r"Part 1.*differs from its description"):
        check_plan_for_build(plan((0, 5)), probe, sidecar)


def test_build_check_without_sidecar_skips_only_that_check(tmp_path):
    import pytest

    from scanner.errors import PlanFileError
    from scanner.film.validation import check_plan_for_build

    _video, probe, _sidecar, plan = _build_fixture(tmp_path)
    check_plan_for_build(plan((0, 5)), probe, lambda _p: None)
    with pytest.raises(PlanFileError, match="ends at 75.0s"):
        check_plan_for_build(plan((50, 75)), probe, lambda _p: None)


def test_build_check_refuses_overlap_within_a_source(tmp_path):
    import pytest

    from scanner.errors import PlanFileError
    from scanner.film.validation import check_plan_for_build

    _video, probe, sidecar, plan = _build_fixture(tmp_path)
    with pytest.raises(PlanFileError, match=r"Part 2 .*overlaps part 1"):
        check_plan_for_build(plan((0, 10), (5, 15)), probe, sidecar)


def test_build_check_unreadable_source(tmp_path):
    import pytest

    from scanner.errors import PlanFileError
    from scanner.film.validation import check_plan_for_build

    _video, _probe, sidecar, plan = _build_fixture(tmp_path)

    def broken(_path):
        raise RuntimeError("ffprobe failed")

    with pytest.raises(PlanFileError, match=r"Part 1 .*cannot be read"):
        check_plan_for_build(plan((0, 5)), broken, sidecar)

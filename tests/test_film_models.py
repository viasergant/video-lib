from __future__ import annotations

from pathlib import Path

import pytest

from scanner.config import FILM_MAX_PARTS_LIMIT, FILM_MAX_SCENARIO_CHARS
from scanner.film.models import EditPlan, FilmRequest, LibraryVideo, Part

SRC = Path("/videos/a.mov")


def make_request(**kwargs):
    base = {
        "folder": Path("/videos"),
        "output": Path("/out/film.mp4"),
        "scenario": "a trip",
        "target_seconds": 60.0,
        "max_parts": 12,
    }
    base.update(kwargs)
    return FilmRequest(**base)


class TestPart:
    def test_valid(self):
        assert Part(SRC, 0.0, 2.5).length == 2.5

    @pytest.mark.parametrize("start,end", [(-0.1, 1.0), (1.0, 1.0), (2.0, 1.0)])
    def test_rejects_bad_times(self, start, end):
        with pytest.raises(ValueError):
            Part(SRC, start, end)

    def test_rejects_relative_source(self):
        with pytest.raises(ValueError):
            Part(Path("a.mov"), 0.0, 1.0)


class TestLibraryVideo:
    def test_valid(self):
        assert LibraryVideo("v01", SRC, 10.0, "d").id == "v01"

    def test_rejects_empty_id_and_zero_duration(self):
        with pytest.raises(ValueError):
            LibraryVideo("", SRC, 10.0, "d")
        with pytest.raises(ValueError):
            LibraryVideo("v01", SRC, 0.0, "d")


class TestEditPlan:
    def test_total_seconds_sums_parts(self):
        plan = EditPlan("s", 10.0, 5, "t", [Part(SRC, 0, 2), Part(SRC, 5, 8)])
        assert plan.total_seconds == 5.0

    def test_rejects_empty_parts_and_wrong_version(self):
        with pytest.raises(ValueError):
            EditPlan("s", 10.0, 5, "t", [])
        with pytest.raises(ValueError):
            EditPlan("s", 10.0, 5, "t", [Part(SRC, 0, 1)], version=2)

    def test_max_parts_boundary(self):
        parts = [Part(SRC, i, i + 1) for i in range(3)]
        EditPlan("s", 10.0, 3, "t", parts)
        with pytest.raises(ValueError):
            EditPlan("s", 10.0, 2, "t", parts)


class TestFilmRequest:
    def test_valid(self):
        assert make_request().max_parts == 12

    def test_scenario_boundaries(self):
        make_request(scenario="x" * FILM_MAX_SCENARIO_CHARS)
        with pytest.raises(ValueError):
            make_request(scenario="x" * (FILM_MAX_SCENARIO_CHARS + 1))
        with pytest.raises(ValueError):
            make_request(scenario="   ")

    def test_scenario_not_needed_with_saved_plan(self):
        make_request(scenario="", plan_path=Path("/p.plan.json"))

    def test_plan_only_and_plan_conflict(self):
        with pytest.raises(ValueError):
            make_request(plan_only=True, plan_path=Path("/p.plan.json"))

    def test_target_seconds_must_be_positive(self):
        with pytest.raises(ValueError):
            make_request(target_seconds=0)

    @pytest.mark.parametrize("value", [0, FILM_MAX_PARTS_LIMIT + 1])
    def test_max_parts_outside_range(self, value):
        with pytest.raises(ValueError):
            make_request(max_parts=value)

    @pytest.mark.parametrize("value", [1, FILM_MAX_PARTS_LIMIT])
    def test_max_parts_boundaries_accepted(self, value):
        assert make_request(max_parts=value).max_parts == value

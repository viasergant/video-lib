from __future__ import annotations

import json
from pathlib import Path

import pytest

from scanner.errors import PlanFileError
from scanner.film.models import EditPlan, Part
from scanner.film.plan_io import read_plan, write_plan

SRC = Path("/videos/a.mov")


def make_plan():
    return EditPlan(
        scenario="Поїздка: сімейне відео",
        target_seconds=40.0,
        max_parts=8,
        title="Road trip",
        parts=[Part(SRC, 0.0, 5.0, "opening"), Part(SRC, 10.0, 12.5, "")],
    )


def raw_document(**overrides):
    doc = {
        "version": 1,
        "scenario": "s",
        "target_seconds": 10,
        "max_parts": 5,
        "title": "t",
        "parts": [{"source": "/videos/a.mov", "start": 0, "end": 2, "reason": "r"}],
    }
    doc.update(overrides)
    return doc


def write_raw(tmp_path, doc):
    path = tmp_path / "p.plan.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_round_trip(tmp_path):
    path = tmp_path / "film.plan.json"
    write_plan(make_plan(), path)
    assert read_plan(path) == make_plan()


def test_file_matches_contract(tmp_path):
    path = tmp_path / "film.plan.json"
    write_plan(make_plan(), path)
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)
    assert list(data) == [
        "version",
        "scenario",
        "target_seconds",
        "max_parts",
        "title",
        "parts",
    ]
    assert data["version"] == 1
    assert set(data["parts"][0]) == {"source", "start", "end", "reason"}
    assert "\n  " in text  # indented
    assert "Поїздка" in text  # UTF-8, not escaped


def test_atomic_write_leaves_no_temp_file(tmp_path):
    path = tmp_path / "film.plan.json"
    write_plan(make_plan(), path)
    assert [p.name for p in tmp_path.iterdir()] == ["film.plan.json"]


def test_failed_write_keeps_old_file_and_no_temp(tmp_path, monkeypatch):
    path = tmp_path / "film.plan.json"
    path.write_text("old", encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("scanner.film.plan_io.os.replace", boom)
    with pytest.raises(OSError):
        write_plan(make_plan(), path)
    assert path.read_text(encoding="utf-8") == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["film.plan.json"]


def test_unsupported_version(tmp_path):
    with pytest.raises(PlanFileError, match="unsupported plan version 2"):
        read_plan(write_raw(tmp_path, raw_document(version=2)))


@pytest.mark.parametrize("parts", [[], None, "x"])
def test_empty_or_bad_parts(tmp_path, parts):
    with pytest.raises(PlanFileError, match="no parts"):
        read_plan(write_raw(tmp_path, raw_document(parts=parts)))


def test_relative_source_names_position(tmp_path):
    doc = raw_document(parts=[{"source": "a.mov", "start": 0, "end": 1}])
    with pytest.raises(PlanFileError, match="Part 1.*absolute"):
        read_plan(write_raw(tmp_path, doc))


@pytest.mark.parametrize("field", ["start", "end"])
def test_non_numeric_times(tmp_path, field):
    part = {"source": "/v/a.mov", "start": 0, "end": 1}
    part[field] = "soon"
    with pytest.raises(PlanFileError, match=f"Part 1.*'{field}' must be a number"):
        read_plan(write_raw(tmp_path, raw_document(parts=[part])))


def test_end_before_start_names_part(tmp_path):
    good = {"source": "/v/a.mov", "start": 0, "end": 1}
    bad = {"source": "/v/b.mov", "start": 5, "end": 2}
    with pytest.raises(PlanFileError, match=r"Part 2 \(b.mov\)"):
        read_plan(write_raw(tmp_path, raw_document(parts=[good, bad])))


def test_unknown_keys_ignored_and_reason_optional(tmp_path):
    doc = raw_document(
        extra="x", parts=[{"source": "/v/a.mov", "start": 0, "end": 1, "x": 1}]
    )
    plan = read_plan(write_raw(tmp_path, doc))
    assert plan.parts[0].reason == ""


def test_too_many_parts(tmp_path):
    parts = [{"source": "/v/a.mov", "start": i, "end": i + 1} for i in range(3)]
    with pytest.raises(PlanFileError, match="limit is 2"):
        read_plan(write_raw(tmp_path, raw_document(max_parts=2, parts=parts)))


def test_missing_max_parts_uses_default(tmp_path):
    doc = raw_document(parts=[{"source": "/v/a.mov", "start": 0, "end": 1}])
    del doc["max_parts"]
    assert read_plan(write_raw(tmp_path, doc), default_max_parts=12).max_parts == 12


def test_unreadable_and_invalid_json(tmp_path):
    with pytest.raises(PlanFileError, match="Cannot read"):
        read_plan(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    with pytest.raises(PlanFileError, match="not valid JSON"):
        read_plan(bad)
    arr = tmp_path / "arr.json"
    arr.write_text("[]", encoding="utf-8")
    with pytest.raises(PlanFileError, match="JSON object"):
        read_plan(arr)

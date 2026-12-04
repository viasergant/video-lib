from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from scanner.errors import PlanningError, UsageLimitReached, VisionBackendError
from scanner.film.models import FilmRequest, LibraryVideo
from scanner.film.planner import plan_film

SECRET = "SECRET-SCENARIO-TEXT"
DESC = "PRIVATE-DESCRIPTION"
LIB = [
    LibraryVideo("v01", Path("/v/a.mp4"), 58.2, DESC),
    LibraryVideo("v02", Path("/v/b.mp4"), 30.0, DESC),
]


class FakePlanner:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts: list[str] = []

    def complete(self, prompt):
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def request(**kwargs):
    base = {
        "folder": Path("/v"),
        "output": Path("/o/f.mp4"),
        "scenario": f"Make it {SECRET}",
        "target_seconds": 8.0,
        "max_parts": 5,
    }
    base.update(kwargs)
    return FilmRequest(**base)


def answer(parts, title="T", **extra):
    return json.dumps({"title": title, "parts": parts, **extra})


GOOD = [
    {"video": "v01", "start": 0, "end": 5, "reason": "a"},
    {"video": "v02", "start": 1, "end": 4},
]


def test_plain_answer_maps_ids_to_paths():
    outcome = plan_film(request(), LIB, FakePlanner(answer(GOOD)))
    assert [p.source for p in outcome.plan.parts] == [
        Path("/v/a.mp4"),
        Path("/v/b.mp4"),
    ]
    assert outcome.plan.title == "T"
    assert outcome.plan.scenario.endswith(SECRET)


@pytest.mark.parametrize(
    "wrap",
    [
        lambda s: f"```json\n{s}\n```",
        lambda s: f"Sure! Here is the plan:\n{s}\nHope it helps {{really}}",
    ],
)
def test_fenced_and_prose_answers_are_parsed(wrap):
    outcome = plan_film(request(), LIB, FakePlanner(wrap(answer(GOOD))))
    assert len(outcome.plan.parts) == 2


def test_invalid_parts_are_dropped_with_warning():
    bad = GOOD + [{"video": "v09", "start": 0, "end": 1}]
    outcome = plan_film(request(), LIB, FakePlanner(answer(bad)))
    assert len(outcome.plan.parts) == 2
    assert any("part 3 dropped" in w for w in outcome.warnings)


def test_one_corrective_request_when_nothing_valid():
    planner = FakePlanner(
        answer([{"video": "v01", "start": 50, "end": 99}]), answer(GOOD)
    )
    outcome = plan_film(request(), LIB, planner)
    assert len(planner.prompts) == 2
    assert "previous answer had these problems" in planner.prompts[1]
    assert "v01 is 58.2s long" in planner.prompts[1]
    assert len(outcome.plan.parts) == 2


def test_planning_error_after_the_retry():
    planner = FakePlanner("no json here", "still none")
    with pytest.raises(PlanningError):
        plan_film(request(), LIB, planner)
    assert len(planner.prompts) == 2


def test_no_match_answer_reports_problem_without_retry():
    planner = FakePlanner(answer([], problem="only indoor clips, no beach"))
    with pytest.raises(PlanningError, match="no beach"):
        plan_film(request(), LIB, planner)
    assert len(planner.prompts) == 1


def test_errors_from_the_planner_propagate():
    with pytest.raises(UsageLimitReached):
        plan_film(request(), LIB, FakePlanner(UsageLimitReached("limit")))
    with pytest.raises(VisionBackendError):
        plan_film(request(), LIB, FakePlanner(VisionBackendError("down")))


def test_excess_parts_are_cut_to_the_limit():
    many = [{"video": "v01", "start": i * 2, "end": i * 2 + 1} for i in range(4)]
    planner = FakePlanner(answer(many), answer(many))
    outcome = plan_film(request(max_parts=2, target_seconds=2.0), LIB, planner)
    assert len(outcome.plan.parts) == 2
    assert any("only the first 2" in w for w in outcome.warnings)


def test_prompt_contains_scenario_limits_and_footage():
    planner = FakePlanner(answer(GOOD))
    plan_film(request(), LIB, planner)
    prompt = planner.prompts[0]
    assert (
        SECRET in prompt and "about 8 seconds" in prompt and "at most 5 parts" in prompt
    )
    assert "## v01 duration=58.2s" in prompt


def test_nothing_sensitive_logged_at_info_or_above(caplog):
    caplog.set_level(logging.INFO)
    planner = FakePlanner(
        answer([{"video": "v09", "start": 0, "end": 1}]), answer(GOOD)
    )
    plan_film(request(), LIB, planner)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert SECRET not in text and DESC not in text


# ---------------------------------------------------------------------------
# Length and part-limit handling
# ---------------------------------------------------------------------------

LONG_LIB = [
    LibraryVideo("v01", Path("/v/a.mp4"), 100.0, DESC),
    LibraryVideo("v02", Path("/v/b.mp4"), 100.0, DESC),
]


def segs(*pairs):
    return [{"video": v, "start": s, "end": e} for v, s, e in pairs]


def test_plan_within_tolerance_needs_one_request():
    planner = FakePlanner(answer(segs(("v01", 0, 10), ("v02", 0, 10))))
    plan_film(request(target_seconds=20.0), LONG_LIB, planner)
    assert len(planner.prompts) == 1


def test_overlong_plan_gets_one_corrective_request_listing_problems():
    planner = FakePlanner(
        answer(segs(("v01", 0, 30), ("v02", 0, 30))),
        answer(segs(("v01", 0, 10), ("v02", 0, 10))),
    )
    outcome = plan_film(request(target_seconds=20.0), LONG_LIB, planner)
    assert len(planner.prompts) == 2
    assert "total length was 60s, wanted about 20s" in planner.prompts[1]
    assert outcome.plan.total_seconds == 20.0


def test_too_many_parts_is_listed_in_the_retry():
    many = segs(*[("v01", i * 3, i * 3 + 2) for i in range(4)])
    planner = FakePlanner(answer(many), answer(many[:2]))
    plan_film(request(max_parts=2, target_seconds=4.0), LONG_LIB, planner)
    assert "too many parts: 4, limit 2" in planner.prompts[1]


def test_still_overlong_after_retry_is_trimmed_from_the_end():
    big = answer(segs(("v01", 0, 30), ("v02", 0, 30), ("v01", 50, 80)))
    planner = FakePlanner(big, big)
    outcome = plan_film(request(target_seconds=50.0), LONG_LIB, planner)
    assert len(planner.prompts) == 2
    parts = outcome.plan.parts
    assert [p.length for p in parts] == [30.0, 20.0]  # last dropped, previous shortened
    assert outcome.plan.total_seconds == 50.0


def test_trim_drops_a_leftover_sliver_instead_of_keeping_it():
    big = answer(segs(("v01", 0, 30), ("v02", 0, 30.2)))
    outcome = plan_film(request(target_seconds=30.0), LONG_LIB, FakePlanner(big, big))
    assert [p.length for p in outcome.plan.parts] == [pytest.approx(30.0)]


def test_too_short_plan_is_kept_with_a_warning():
    short = answer(segs(("v01", 0, 5)))
    planner = FakePlanner(short, short)
    outcome = plan_film(request(target_seconds=60.0), LONG_LIB, planner)
    assert len(planner.prompts) == 2
    assert outcome.plan.total_seconds == 5.0
    assert any("shorter than the target" in w for w in outcome.warnings)


def test_footage_shorter_than_target_is_reported():
    short_lib = [LibraryVideo("v01", Path("/v/a.mp4"), 10.0, DESC)]
    same = answer(segs(("v01", 0, 10)))
    outcome = plan_film(
        request(target_seconds=60.0), short_lib, FakePlanner(same, same)
    )
    assert any("footage totals 10.0s" in w for w in outcome.warnings)


def test_never_more_than_two_requests_and_limit_always_holds():
    many = answer(segs(*[("v01", i * 3, i * 3 + 2) for i in range(6)]))
    planner = FakePlanner(many, many)
    outcome = plan_film(request(max_parts=3, target_seconds=100.0), LONG_LIB, planner)
    assert len(planner.prompts) == 2
    assert len(outcome.plan.parts) <= 3


def test_failed_retry_keeps_the_first_valid_plan():
    planner = FakePlanner(answer(segs(("v01", 0, 50))), "garbage")
    outcome = plan_film(request(target_seconds=10.0), LONG_LIB, planner)
    assert outcome.plan.total_seconds == 10.0


def test_retry_errors_propagate():
    planner = FakePlanner(answer(segs(("v01", 0, 50))), UsageLimitReached("limit"))
    with pytest.raises(UsageLimitReached):
        plan_film(request(target_seconds=10.0), LONG_LIB, planner)

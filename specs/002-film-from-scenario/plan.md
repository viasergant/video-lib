# Implementation Plan: Film From Scenario

**Branch**: `002-film-from-scenario` | **Date**: 2026-12-04 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/002-film-from-scenario/spec.md`

## Summary

Add a second command, `film`, next to `scan`. It reads the JSON sidecars the scanner already wrote,
turns them into a compact text "footage list" with short ids (`v01`, `v02`, ...), asks a text-only
language model (the Claude subscription CLI, with all tools disabled) to choose parts, validates
the answer, saves it as an editable plan file, and renders the film with a single ffmpeg run (per-part cut,
normalise size/orientation/frame rate/audio, concatenate). The plan can be reviewed, edited and rebuilt
without a new planning request. The approach was prototyped on the real library: a planning call took 4.3 s
and about 4.5k tokens and returned valid parts; a 3-part render of upright HEVC `.MOV` plus a landscape `.mp4`
came out at exactly 10.0 s with the upright clip pillarboxed, not stretched. See [research.md](research.md).

## Technical Context

**Language/Version**: Python >= 3.10 (existing)

**Primary Dependencies**: no new Python dependencies; `ffmpeg` and `ffprobe` (already required) for rendering; the `claude` CLI (already optional prerequisite from feature 001) for planning

**Storage**: reads `<video>.<ext>.json` sidecars; writes the film file and a `<film>.plan.json` plan file; temporary partial output only

**Testing**: pytest + pytest-mock; ffmpeg/ffprobe and the planning model are injected and mocked in unit tests

**Target Platform**: macOS (dev) and Ubuntu 22.04 (existing)

**Project Type**: single-project CLI (`scanner/` package, new `scanner/film/` subpackage, new `film` entry point)

**Performance Goals**: plan for a library of up to 50 videos in under 2 minutes (SC-005); about 70 KB of footage text at that size, so a planning request fits one call

**Constraints**: planning input budget 60,000 characters; one corrective planning retry at most; render timeout 3600 s; output is written to a partial file and renamed only on success; source videos are read-only

**Scale/Scope**: personal libraries of a handful to about 50 analysed videos; films of tens of seconds to a few minutes

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | How the plan satisfies it |
|-----------|--------|---------------------------|
| I. Sidecar contract and idempotency | PASS, with a wording amendment recommended | Sidecars are only read, never changed; source videos are never modified. The principle's first sentence says the scanner's "sole product" is a sidecar. The new plan file is a second public contract (versioned schema) and the film a second product, so a MINOR amendment (1.1.0) is recommended to say tools may also produce plan files and films under the same atomic-write and never-touch-sources rules. Tracked in Complexity Tracking. |
| II. Layered pipeline | PASS | `film.cli` -> `film.planner` / `film.render` -> `video.probe`, `output.sidecar` -> `film.models`. ffmpeg is reached only from `film/render.py` and `video/probe.py`; the model only through `analysis/claude_cli.py`; the planner depends on a `TextPlanner` Protocol so it is testable without either. |
| III. Tests accompany changes | PASS | Test file per new module; subprocess and model mocked; edge cases listed in the spec each map to a test (see tasks later). |
| IV. Resilient, bounded processing | PASS | Timeouts on planning and rendering; partial-file-then-rename; temp cleanup in `finally`; usage limit stops with exit 2; actionable errors for missing ffmpeg/CLI. |
| V. Observability and safe output | PASS | Logs name the stage, never scenario text or descriptions above DEBUG; the planning call has tools disabled so text embedded in descriptions cannot read local files (lesson from the 001 security finding); arguments are validated at the CLI boundary; paths passed to ffmpeg are absolute and in an argv list. |
| Tech constraints | PASS | No new dependency; fully typed; `ruff`/`black`/`mypy` for new code; README updated. |

**Post-design re-check**: unchanged. No gate failures.

## Project Structure

### Documentation (this feature)

```text
specs/002-film-from-scenario/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── cli.md             # `film` command, options, exit codes, messages
│   ├── plan-file.md       # editable edit-plan JSON (version 1)
│   ├── llm-planning.md    # footage list, prompt rules, expected answer, retry
│   └── render.md          # ffmpeg filter-graph contract and output rules
└── tasks.md               # created later by /speckit-tasks
```

### Source Code (repository root)

```text
scanner/
├── film/
│   ├── __init__.py
│   ├── models.py          # NEW: FilmRequest, LibraryVideo, Part, EditPlan, RenderInfo
│   ├── library.py         # NEW: load described videos from a folder, build the footage list text
│   ├── planner.py         # NEW: TextPlanner Protocol, plan_film(), prompt build, parse, retry, fit-to-length
│   ├── validation.py      # NEW: pure part validation and clean-up
│   ├── plan_io.py         # NEW: read/write the plan file (versioned, atomic)
│   ├── render.py          # NEW: filter-graph build, ffmpeg run, partial file, cleanup
│   └── cli.py             # NEW: click command `film`
├── analysis/claude_cli.py # CHANGED: add text-only request path (`ClaudeCliTextPlanner`, tools disabled)
├── video/probe.py         # CHANGED: add probe_render_info() (rotation, audio presence, real duration)
├── config.py              # CHANGED: film defaults and limits
└── errors.py              # CHANGED: PlanningError, RenderError, PlanFileError
film.py                    # NEW: entry-point shim like scan.py
pyproject.toml             # CHANGED: `film` console script
tests/
├── test_film_models.py  test_film_library.py  test_film_planner.py
├── test_film_validation.py  test_film_plan_io.py  test_film_render.py  test_film_cli.py
├── test_analysis_claude_cli.py   # CHANGED: text-only path
└── test_video_probe.py           # CHANGED: probe_render_info
README.md                  # CHANGED: film command docs
```

**Structure Decision**: one new subpackage, `scanner/film/`, so the film code does not mix with the
scanner stages; shared infrastructure (probe, Claude CLI, sidecar reading, sampling helper, errors)
is reused rather than copied.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Second console entry point `film` and subpackage `scanner/film/` | A different job (editing, not scanning) with its own options and outputs | Adding flags to `scan` would mix unrelated options and break `scan`'s single purpose |
| Constitution principle I wording ("sole product") | The feature adds a plan file and a film as new outputs | Reading the principle strictly would forbid the feature; a MINOR amendment keeps the rules (atomic writes, sources untouched) and extends them |
| Only the Claude CLI planner in v1, behind a `TextPlanner` Protocol | The user's default; avoids duplicating Gemini key plumbing | Supporting Gemini and Ollama now adds code and tests nobody asked for; the Protocol keeps them cheap to add later |

---

description: "Task list for the film-from-scenario feature (film command)"
---

# Tasks: Film From Scenario

**Input**: Design documents from `/specs/002-film-from-scenario/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/ (cli.md, plan-file.md, llm-planning.md, render.md), quickstart.md

**Tests**: Included. Constitution principle III and spec FR-018 require tests with every behavioural change. Unit tests mock ffmpeg/ffprobe and the planning model (no real `claude`, `ffmpeg` or network). Run with bare `pytest` after `source .venv/bin/activate`.

**Organization**: Grouped by user story. All paths are relative to the repository root. Within a story, test tasks come before the implementation they cover and should fail first.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an incomplete task)
- **[Story]**: US1, US2, US3 (maps to spec.md user stories)
- Field citations use `data-model.md` plus the exact `Entity.field`; the canonical constraints live there and are not repeated here.

## Phase 1: Setup

**Purpose**: Package skeleton, entry point and a recorded baseline.

- [X] T001 [P] Create the empty package `scanner/film/__init__.py`
- [X] T002 [P] Add the `film = "scanner.film.cli:main"` console script to `pyproject.toml` and create the shim `film.py` at the repository root, mirroring `scan.py`
- [X] T003 Run `pytest`, `ruff check .`, `black --check scanner tests` and `mypy scanner` on the branch and note the pre-existing counts (feature 001 left: 309 tests pass, ruff 60, black 12 files, mypy 13) so later failures can be attributed correctly

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Errors, constants, data types, probing and plan-file I/O that every story uses.

**CRITICAL**: No user story work can begin until this phase is complete.

- [X] T004 [P] Add `PlanningError`, `RenderError` and `PlanFileError` to `scanner/errors.py` as listed in `data-model.md` (Errors table); keep `UsageLimitReached` and `ClaudeCliSetupError` as they are
- [X] T005 [P] Add film constants to `scanner/config.py`: default target length 60 s, default part limit 12, footage-list budget 60,000 characters, planning timeout 180 s, render timeout 3600 s, output frame rate 30, canvas sizes 1920x1080 and 1080x1920, part end-clamp 0.25 s, duration-match tolerance 0.5 s, length tolerance 10%, footage-list line caps (summary 400, frame 140, speech 120 characters; 6 speech and 6 frame lines per video when trimming)
- [X] T006 [P] Create `scanner/film/models.py` with `FilmRequest`, `LibraryVideo`, `Part` and `EditPlan` dataclasses; enforce the constraints of `data-model.md` `FilmRequest.scenario`, `FilmRequest.target_seconds`, `FilmRequest.max_parts`, `FilmRequest.plan_only`, `FilmRequest.plan_path`, `LibraryVideo.id`, `LibraryVideo.duration_seconds`, `Part.start`, `Part.end`, `EditPlan.version`, `EditPlan.parts` and the derived `EditPlan.total_seconds` (raise `ValueError` on violation; path and file-existence checks stay in the CLI)
- [X] T007 [P] Add the `RenderInfo` dataclass to `scanner/models.py` next to `VideoMeta` (fields and displayed-orientation rule from `data-model.md` `RenderInfo.duration_seconds`, `RenderInfo.width`, `RenderInfo.height`, `RenderInfo.rotation`, `RenderInfo.has_audio`, `RenderInfo.hdr`); it lives in the shared models module so `video/probe.py` does not import from `film/`
- [X] T008 Update `tests/test_errors.py` and `tests/test_config.py` for the new errors (hierarchy and messages) and constants (documented defaults; defaults satisfy the length tolerance maths) (depends on T004, T005)
- [X] T009 Create `tests/test_film_models.py` and update `tests/test_models.py`: every constraint cited in T006 and T007 is accepted at the boundary and rejected just outside it; `total_seconds` sums part lengths; upright detection for rotation 90 and 270 (depends on T006, T007)
- [X] T010 Update `tests/test_video_probe.py` with fake ffprobe JSON for `probe_render_info`: rotation from display-matrix side data (-90 becomes 270, 90, 180, 0), audio present and absent, HDR transfers `smpte2084` and `arib-std-b67` versus `bt709`, real duration, missing video stream and ffprobe failure raise `RuntimeError` (depends on T007)
- [X] T011 Add `probe_render_info(path) -> RenderInfo` to `scanner/video/probe.py` using the same subprocess pattern, timeout and error handling as `probe_video`; cite `data-model.md` `RenderInfo.rotation` for the normalisation (depends on T007, T010)
- [X] T012 Create `tests/test_film_plan_io.py`: write then read round-trips a plan; the file matches `contracts/plan-file.md` (version, keys, indentation, UTF-8 non-ASCII text); atomic write leaves no temp file and no partial file on error; reading rejects wrong `EditPlan.version`, empty `EditPlan.parts`, non-absolute `Part.source`, non-numeric `Part.start`/`Part.end`; unknown extra keys ignored; missing `Part.reason` accepted (depends on T004, T006)
- [X] T013 Create `scanner/film/plan_io.py` with `write_plan(plan, path)` (atomic: temp file then `os.replace`) and `read_plan(path)` raising `PlanFileError` with the messages in `contracts/plan-file.md`; cite `data-model.md` `EditPlan.version`, `EditPlan.parts`, `Part.source`, `Part.start`, `Part.end` and `Part.reason` (depends on T004, T006, T012)

**Checkpoint**: Foundation ready; user stories can begin.

---

## Phase 3: User Story 1 - Turn a scenario into a finished film (Priority: P1) MVP

**Goal**: `film --folder F --output out.mp4 --scenario "..."` produces a playable film made only from parts of the user's analysed videos, with a plan file saved beside it.

**Independent Test**: With the model and ffmpeg mocked, the command writes the plan file and a film under the output name, prints the summary and exits 0; with the real tools (quickstart.md step 3) a single film plays start to end with sound.

### Tests for User Story 1

- [X] T014 [P] [US1] Create `tests/test_film_library.py`: videos with readable sidecars are loaded and numbered `v01`, `v02`, ... in sorted file-name order; missing or unreadable sidecars are skipped and counted; `--recursive` finds sub-folders; the footage list matches `contracts/llm-planning.md` (header, summary, frame lines, speech lines, truncation lengths); a synthetic 50-video library fits the budget or is trimmed in the order of research R2 and the excluded videos are reported; empty library returns no videos
- [X] T015 [P] [US1] Create `tests/test_film_validation.py`: a part is dropped with a message naming its position for unknown id, `start` below 0, `end` not after `start`, `end` past the real duration (clamped when within the 0.25 s overrun, dropped beyond it), and overlap within one video; valid parts pass unchanged; all-invalid input returns no parts
- [X] T016 [P] [US1] Create `tests/test_film_planner.py` with a fake `TextPlanner`: the answer is parsed when plain, fenced or surrounded by prose; ids are mapped to absolute paths; invalid parts are dropped; when no valid part remains exactly one corrective request is made, then `PlanningError`; `UsageLimitReached` and other backend errors propagate or are wrapped as specified in `data-model.md`; no scenario text or description appears in log records at INFO or above
- [X] T017 [P] [US1] Update `tests/test_analysis_claude_cli.py` for the text-only path: argv has `--tools ""` and no `--allowedTools` or Read rule, prompt goes on stdin, `ANTHROPIC_API_KEY`/`ANTHROPIC_AUTH_TOKEN` are removed from the child environment, the planning timeout is passed, the envelope `result` is returned, usage-limit and other failures raise as in the image path, and `validate_claude_model` accepts and rejects the same values the `scan` tests already cover
- [X] T018 [P] [US1] Create `tests/test_film_render.py` with a fake runner and fake probe: the argv follows `contracts/render.md` (absolute paths, `-ss`/`-t` per input, no shell); the graph contains `trim`, `atrim`, `setpts`, `asetpts`, `scale`/`pad`, `fps`, `aresample` and `concat=n=N`; canvas is 1080x1920 when upright parts make up most of the duration, else 1920x1080; a part without audio uses the silent source; success renames the partial file to the output; a duration mismatch over 0.5 s, non-zero exit or timeout raises `RenderError`; the partial file is removed after success, failure and `KeyboardInterrupt`; an HDR source logs the warning; source files are never opened for writing
- [X] T019 [P] [US1] Create `tests/test_film_cli.py` with the library, planner and renderer mocked: happy path writes `<name>.plan.json` beside the output, prints the three summary lines of `contracts/cli.md` and exits 0; an existing output is refused with the overwrite message (exit 1, file untouched) and allowed with `--force`; folder with no analysed videos gives the `scan` hint and makes no planning request; skipped videos give the warning; missing ffmpeg gives its message; planner `UsageLimitReached` exits 2 with no plan and no film; `PlanningError` and `RenderError` exit 1; the scenario can come from `--scenario-file`; giving both or neither scenario option is rejected before any work; `--model` is validated; neither scenario text nor descriptions appear at INFO or above; source files and sidecars are unchanged after a run

### Implementation for User Story 1

- [X] T020 [P] [US1] Create `scanner/film/library.py`: `load_library(folder, recursive)` using `read_sidecar`, building `LibraryVideo` with `data-model.md` `LibraryVideo.id`, `LibraryVideo.duration_seconds`, `LibraryVideo.description`, `LibraryVideo.frame_events` and `LibraryVideo.speech`, returning the skipped count; and `build_footage_list(videos, max_chars)` per `contracts/llm-planning.md` with the trimming order of research R2 (reuse `scanner/utils/sampling.subsample_evenly`) and the list of excluded videos
- [X] T021 [P] [US1] Create `scanner/film/validation.py` with `validate_parts(parts, library)` implementing the rules and messages of T015, citing `data-model.md` `Part.source`, `Part.start` and `Part.end`; pure functions, no I/O
- [X] T022 [P] [US1] Update `scanner/analysis/claude_cli.py`: add `ClaudeCliTextPlanner` (class with `complete(prompt) -> str`) that reuses the existing environment, envelope parsing, failure and usage-limit handling but runs with tools disabled per `contracts/llm-planning.md`, and a public `validate_claude_model(alias)` (moving the pattern now private in `scanner/cli.py`)
- [X] T023 [US1] Create `scanner/film/planner.py`: the `TextPlanner` Protocol and `plan_film(request, library, planner)` that builds the prompt per `contracts/llm-planning.md`, parses the first JSON object, maps ids to paths, runs `validate_parts`, makes one corrective request when no valid part remains, raises `PlanningError`, and never logs scenario text or descriptions above DEBUG (depends on T020, T021)
- [X] T024 [P] [US1] Create `scanner/film/render.py`: `render_film(plan, output, runner, probe)` building the filter graph and canvas of `contracts/render.md`, probing each source with `probe_render_info`, running ffmpeg with `RENDER_TIMEOUT_S`, verifying the partial file's duration, renaming it into place, removing it in `finally`, and warning on HDR (depends on T011)
- [X] T025 [P] [US1] Update `scanner/cli.py` to use the public `validate_claude_model` from `scanner/analysis/claude_cli.py` instead of its private pattern, leaving behaviour and the existing `scan` tests unchanged (depends on T022)
- [X] T026 [US1] Create `scanner/film/cli.py`: the click command `film` with `--folder`, `--output`, `--scenario`, `--scenario-file`, `--recursive`, `--force`, `--model`, `--verbose`, the validation, order of work, messages, summary and exit codes of `contracts/cli.md`, using `check_claude_cli` before planning, writing the plan with `write_plan`, then rendering; validate options at the CLI boundary per `data-model.md` `FilmRequest.scenario` and `FilmRequest.output`; use the config defaults for target length and part limit for now (options come in US3) (depends on T013, T020–T025)

**Checkpoint**: User Story 1 works end to end and is testable on its own.

---

## Phase 4: User Story 2 - Review the plan before spending time on rendering (Priority: P2)

**Goal**: `--plan-only` stops after writing the plan; `--plan FILE` builds from a saved or hand-edited plan with no planning request and with clear refusals for faulty entries.

**Independent Test**: Plan-only writes the plan and no film; editing one part and building from the plan produces a film whose parts match, with the planner never called; a part beyond a video's length is refused by position, exit 1, no film.

### Tests for User Story 2

- [X] T027 [P] [US2] Update `tests/test_film_cli.py`: `--plan-only` writes the plan, prints the plan line and part count, writes no film and does not require ffmpeg; `--plan FILE` builds without calling the planner or the Claude preflight and without scenario options; `--plan` combined with `--plan-only` or a scenario option is rejected before any work; a plan part with a missing file, an end beyond the real duration, or a real duration more than 0.5 s different from its sidecar fails with the message naming the part, exit 1, no film; the default plan path is `<output name>.plan.json`
- [X] T028 [P] [US2] Update `tests/test_film_validation.py`: `check_plan_for_build` refuses a missing source file, an end beyond the real duration (0.25 s clamp), a real duration differing from the sidecar duration by more than 0.5 s, and overlap within one source, each with the message format of `contracts/plan-file.md`; a source without a sidecar skips only the sidecar-duration check

### Implementation for User Story 2

- [X] T029 [US2] Update `scanner/film/validation.py`: add `check_plan_for_build(plan, probe, sidecar_duration)` for the build-time rules of `contracts/plan-file.md`, citing `data-model.md` `EditPlan.parts`, `Part.source`, `Part.start` and `Part.end` (depends on T021, T028)
- [X] T030 [US2] Update `scanner/film/cli.py`: add `--plan-only` and `--plan`, reject the invalid combinations per `data-model.md` `FilmRequest.plan_only` and `FilmRequest.plan_path`, skip library loading, planning and the Claude preflight when a plan is given, run `read_plan` and `check_plan_for_build` before rendering, and print the plan-only summary (depends on T026, T029)

**Checkpoint**: User Stories 1 and 2 both work independently.

---

## Phase 5: User Story 3 - Control the length and size of the film (Priority: P3)

**Goal**: `--target-seconds` and `--max-parts` steer the plan; the film lands within 10% of the target when enough footage exists.

**Independent Test**: With a fake planner that returns an overlong plan, the corrective request is made once and the result is trimmed deterministically to within tolerance; the summary shows the target and the actual length.

### Tests for User Story 3

- [X] T031 [P] [US3] Update `tests/test_film_planner.py`: a plan with more parts than `FilmRequest.max_parts` or a total outside 10% of `FilmRequest.target_seconds` triggers exactly one corrective request listing the problems; after it, an overlong plan is trimmed from the end (last part shortened, trailing parts dropped) and a too-short plan is kept with a warning; never more than two planning requests per run; the final part count never exceeds the limit; when footage is shorter than the target the result says so
- [X] T032 [P] [US3] Update `tests/test_film_cli.py`: `--target-seconds` at or below 0 and `--max-parts` below 1 are rejected before any work; the defaults (60 s, 12) are used and shown in the summary when the options are omitted; the summary line shows length against target; the options are passed through to the planner

### Implementation for User Story 3

- [X] T033 [US3] Update `scanner/film/planner.py`: add the fit-to-length step (corrective request with the problem list, deterministic trim, short-footage warning) and part-limit enforcement, citing `data-model.md` `FilmRequest.target_seconds`, `FilmRequest.max_parts`, `EditPlan.parts` and `EditPlan.total_seconds` (depends on T023, T031)
- [X] T034 [US3] Update `scanner/film/cli.py`: add `--target-seconds` (greater than 0) and `--max-parts` (minimum 1) as in `contracts/cli.md`, matching `data-model.md` `FilmRequest.target_seconds` and `FilmRequest.max_parts`, pass them to the planner and show the defaults in the summary (depends on T030, T033, T032)

**Checkpoint**: All user stories independently functional.

---

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T035 Update `README.md`: the `film` command with options, exit codes, the plan file format and editing tips, the footage text sent to Anthropic (privacy), usage-limit behaviour and quota notes, the HDR limitation, and a project-structure update for `scanner/film/`
- [X] T036 Run `ruff check`, `black --check` and `mypy scanner` on all new and changed files, fix findings in them (leave pre-existing findings in untouched code), and run `pytest --cov=scanner` to confirm coverage of `scanner/` is at least 80%
- [X] T037 Run quickstart.md scenarios 1 to 5 against the real library in `/Users/Serhiy_Piddubchak/Documents/video`, including a film that mixes upright `.MOV` clips and the landscape `.mp4`; check with `ffprobe` that the film's duration matches the plan within 0.5 s, that video and audio durations agree within 0.2 s (SC-006), and that nothing is stretched
- [X] T038 Measure planning on a synthetic library of 50 sidecars (copies of the real ones under new names in a temp folder, with matching dummy videos or `--plan-only`): record planning time and tokens, and whether the 60,000-character budget trimmed anything, in `research.md` R8 and the README (SC-005)
- [ ] T039 Run `/speckit-constitution` as its own step to amend principle I to version 1.1.0 so it covers plan files and films as additional outputs under the same atomic-write and sources-untouched rules (separate command; not part of implementation edits)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: none
- **Foundational (Phase 2)**: after Setup; blocks all stories
- **US1 (Phase 3)**: after Foundational; MVP
- **US2 (Phase 4)**: after US1 (extends `film/cli.py` and `film/validation.py`)
- **US3 (Phase 5)**: after US2 for `film/cli.py` ordering; its planner work (T033) only needs T023
- **Polish (Phase 6)**: after the stories you ship; T039 can happen any time after T035

### Task-level dependencies

- T008 after T004, T005; T009 after T006, T007; T010 after T007; T011 after T007, T010; T012 after T004, T006; T013 after T012
- T023 after T020, T021; T024 after T011; T025 after T022; T026 after T013 and T020 to T025
- T029 after T021, T028; T030 after T026, T029
- T033 after T023, T031; T034 after T030, T033, T032
- Tests in a story are written before the implementation they cover and should fail first

### Parallel Opportunities

- Phase 1: T001, T002 together
- Phase 2: T004, T005, T006, T007 together
- US1: T014 to T019 together; then T020, T021, T022, T024, T025 (T025 after T022)
- US2: T027, T028 together
- US3: T031, T032 together

### Parallel Example: User Story 1

```text
Task: "tests/test_film_library.py (T014)"
Task: "tests/test_film_validation.py (T015)"
Task: "tests/test_film_planner.py (T016)"
Task: "tests/test_analysis_claude_cli.py text path (T017)"
Task: "tests/test_film_render.py (T018)"
Task: "tests/test_film_cli.py (T019)"
# then
Task: "scanner/film/library.py (T020)"
Task: "scanner/film/validation.py (T021)"
Task: "scanner/analysis/claude_cli.py text planner (T022)"
Task: "scanner/film/render.py (T024)"
```

---

## Implementation Strategy

### MVP First (User Story 1 only)

1. Phase 1 and Phase 2
2. Phase 3 (US1)
3. Stop and validate with quickstart.md step 3 on the real library
4. Defaults (60 s, 12 parts) are used until US3 adds the options

### Incremental Delivery

1. Setup + Foundational
2. US1: one-shot film from a scenario
3. US2: review and rebuild from the plan (saves planning quota)
4. US3: length and part-limit control
5. Polish: README, gates, real-library checks, 50-video measurement, constitution amendment

---

## Notes

- `[P]` tasks touch different files; tasks that edit `film/cli.py`, `film/planner.py`, `film/validation.py` or `claude_cli.py` across stories are sequential on purpose
- `RenderInfo` lives in `scanner/models.py` (not `film/models.py` as the plan's tree shows) so the video layer never imports from `film/`; update plan.md if you want the tree to match
- `scanner/cli.py` (the `scan` command) only changes to share the model-name validator (T025); its behaviour and tests stay the same
- Lessons from feature 001 are built into the tasks: no scenario or description text above DEBUG (T016, T019), cleanup tested on failure and Ctrl-C (T018), model-name validation at the CLI boundary (T017, T026), and a planning call with tools disabled

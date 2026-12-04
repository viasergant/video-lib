---

description: "Task list for exporting clips for a video editor"
---

# Tasks: Export clips for a video editor

**Input**: Design documents from `/specs/004-export-clips-for-editor/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/cli.md, contracts/http-api.md, quickstart.md

**Tests**: Included. The constitution requires a test change with every behavioural change.

**Organization**: Grouped by user story. Quality gate: ruff, black and mypy report no new findings against the baseline measured at T001; pytest passes with `scanner/` coverage at least 80%.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependencies)
- Field citations use the form `data-model.md` `Entity.field`

## Phase 1: Setup

- [X] T001 Record the lint baseline (finding counts and per-file lists for `ruff check .`, `black --check scanner tests`, `mypy scanner`) into the session scratchpad, and run `pytest -q` as the starting point. Compare later with `comm -13 baseline current`.
- [X] T002 [P] Add constants to `scanner/config.py` (clip duration tolerance 0.2 s, stem limit 60 characters, folder text limit 300 characters, per-clip cut timeout, list file name `clips.txt`) and the script `film-clips = "scanner.film.clips_cli:main"` to `pyproject.toml`.

---

## Phase 2: Foundational (blocks all stories)

- [X] T003 [P] Create `tests/test_film_clips.py` with the naming tests: zero padding (2 digits, 3 for 100 parts), stem reduced to `[A-Za-z0-9._-]`, stem cut at the limit, alphabetical order equals plan order, same source used twice gives different names.
- [X] T004 Create `scanner/film/clips.py` with the `Clip` dataclass and `clip_name(number, total, source)` per `data-model.md` `Clip.number`, `Clip.name`, `Clip.start`, `Clip.end`, `Clip.length`, `Clip.reason`, `Clip.state`.

**Checkpoint**: naming tests pass.

---

## Phase 3: User Story 1 - Export the parts of a plan as separate clips (Priority: P1) - MVP

**Goal**: from a plan and a folder, get numbered playable clips, from the command line and from the page.

**Independent Test**: export a 5-part plan into an empty folder: five playable clips in plan order, each within 0.2 s of its part; re-run is refused; cancel leaves no `.partial.mp4`.

### Tests for User Story 1

- [X] T005 [P] [US1] Update `tests/test_film_clips.py` with fake ffmpeg runner and probe: the argv has `-ss`, `-t`, the shared canvas from `choose_canvas`, 30 fps, silent audio when the source has none; all clips written and renamed from `.partial.mp4`; a failing part is reported and the others still get written; a clip whose probed length differs by more than the tolerance (`data-model.md` `Clip.length`) fails; KeyboardInterrupt and ffmpeg timeout remove the partial file; existing names refused without force and replaced with force; files not written by the export are never touched; progress callback called per clip; missing source reports the part number.
- [X] T006 [P] [US1] Create `tests/test_film_clips_cli.py`: options per `contracts/cli.md`, plan must exist and be valid, `--output-dir` equal to, containing or inside `--folder` refused with exit 1 and nothing written, `Clip i/n: name` and final `Clips: ok of n | Length: ... | Folder: ...` lines, exit 1 when any clip failed, exit 0 when all made, existing files listed in the refusal.
- [X] T007 [P] [US1] Update `tests/test_web_jobs.py`: request validation for `data-model.md` `ClipExportRequest.plan_name`, `ClipExportRequest.folder` (empty, spaces, NUL, too long, `..`, leading dot, backslash, inside the source folder, relative resolved under the output folder, absolute used as typed) and `ClipExportRequest.overwrite` (strict boolean); the `clips` job argv (no shell, includes `--folder`); progress from `Clip i/n` lines; result per `data-model.md` `ExportResult.folder`, `ExportResult.clips`, `ExportResult.total_seconds`, `ExportResult.incomplete`; states `succeeded`, `incomplete` (some clips made), `failed` (none), `cancelled` (SIGINT first); existing files without overwrite raise `ExistsError` and start nothing; second job refused while one runs.
- [X] T008 [P] [US1] Update `tests/test_web_server.py`: `POST /api/clips` returns 202 with a job, 400 naming the field, 409 `exists` with names, 409 busy; token, Host and Origin checks apply as for other POST routes.

### Implementation for User Story 1

- [X] T009 [US1] Update `scanner/film/clips.py`: `build_clip_argv` and `export_clips(plan, folder, runner, probe, force, on_progress)` per `research.md` R1 to R3 and R5: one ffmpeg per clip to `.partial.mp4`, length check, `os.replace`, cleanup in `finally`, per-part failures collected, existing-file check, `Clip.state` transitions; reuse `choose_canvas` and `run_ffmpeg` from `scanner/film/render.py`.
- [X] T010 [US1] Create `scanner/film/clips_cli.py` (click command per `contracts/cli.md`; refusal when the folder equals, contains or lies inside `--folder`; prints progress and summary lines; exit codes 0, 1, 130; encoder check with `missing_encoders`), runnable as `python -m scanner.film.clips_cli`.
- [X] T011 [US1] Update `scanner/web/jobs.py`: `validate_clip_request` for `data-model.md` `ClipExportRequest.plan_name`, `ClipExportRequest.folder`, `ClipExportRequest.overwrite`; `JobManager.start_clips` launching `python -m scanner.film.clips_cli`; parse `Clip i/n` and summary lines into progress and `ExportResult`; add the `clips` kind and the terminal state `incomplete`; refuse existing files without overwrite using `ExistsError`.
- [X] T012 [US1] Update `scanner/web/server.py`: route `POST /api/clips` per `contracts/http-api.md`, mapping `RequestError` to 400 with the field, `ExistsError` to 409 `exists`, `JobBusyError` to 409.
- [X] T013 [US1] Update `scanner/web/static/index.html`: an **Export clips** section with the plan selector (from `GET /api/films`), the folder text box, the overwrite confirmation dialog, progress while running, Cancel, the result (folder, clip count, total length) and the states `incomplete` and `failed` with their messages; disabled while another job runs.

**Checkpoint**: US1 works from the command line and the page; run quickstart steps 1 to 5 and 7.

---

## Phase 4: User Story 2 - A list file next to the clips (Priority: P2)

**Goal**: `clips.txt` in the folder, in plan order, listing only clips that exist.

**Independent Test**: after an export, `clips.txt` has one line per clip with name, source, start, end, length and reason; after a cancelled or incomplete export it lists only existing clips.

- [X] T014 [P] [US2] Update `tests/test_film_clips.py`: `clips.txt` content per `data-model.md` `ClipList` (field order, plan order, reason on one line, UTF-8), written atomically, only existing clips listed after a failure or cancel, replaced only with force.
- [X] T015 [US2] Update `scanner/film/clips.py` and `scanner/film/clips_cli.py`: `write_clip_list` called at the end of `export_clips` (also after a failure or interrupt, for clips already finished), listed in the CLI summary.
- [X] T016 [US2] Update `scanner/web/static/index.html`: the result shows the clip list table (number, name, source, start, end, length, state, reason or error) from `ExportResult.clips`.

**Checkpoint**: US2 verified with quickstart step 2.

---

## Phase 5: User Story 3 - Export straight after making a plan (Priority: P3)

**Goal**: the result of Plan only or Make film offers Export clips for that plan.

**Independent Test**: finish a Plan only job; the Export clips section has that plan pre-selected, and exporting gives the same clips as selecting it from the list.

- [X] T017 [US3] Update `scanner/web/static/index.html`: after a finished film or plan job (`result.plan_name`), pre-select that plan in the Export clips section and scroll it into view; refresh the plan selector after every film job. Checked in quickstart step 6 (page script is not unit-tested).

---

## Phase 6: Polish & cross-cutting

- [X] T018 [P] Update `README.md`: the `film-clips` command and options, the page's Export clips control, what is written (clips and `clips.txt`), the overwrite rule, and the project structure list.
- [ ] T019 Run quickstart steps 1 to 5 against the real library in `/Users/Serhiy_Piddubchak/Documents/video` and step 6 and 7 through the running page; record clip lengths with `ffprobe`. Importing into VN (step 8) is the user's check and is reported as not verified by the agent.
- [X] T020 Measure SC-002 (12-part plan export time, state the hardware) and SC-003 (largest difference between clip length and part length), and SC-006 (source checksums before and after).
- [X] T021 Compare `ruff check .`, `black --check scanner tests` and `mypy scanner` with the T001 baseline (no new findings, per tool and per file); run `pytest` with coverage and confirm at least 80%.
- [X] T022 Save a memory note for feature 004 (design, gotchas, verification, open items), and in the final report flag that the constitution amendment (T039 of feature 002) should now also name clips.

---

## Dependencies

- Phase 1 then Phase 2, then US1; US2 and US3 need US1. T009 needs T004; T010 needs T009; T011 needs T010 (child command); T012 needs T011; T013 needs T012.
- Tests T005 to T008 are written before their implementation tasks and fail until then.
- Polish needs all stories.

## Parallel examples

- T002 and T003 can run together; T005, T006, T007, T008 can run together (different files); T014 with T018.

## Implementation strategy

MVP is US1 (T001 to T013): working export from command line and page. Then US2 (list file), then US3 (convenience), then polish.

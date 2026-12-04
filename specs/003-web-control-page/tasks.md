---

description: "Task list for the web control page"
---

# Tasks: Web control page for scan and film

**Input**: Design documents from `/specs/003-web-control-page/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/cli.md, contracts/http-api.md, quickstart.md

**Tests**: Included. The constitution requires a test change with every behavioural change.

**Organization**: Grouped by user story. Quality gate: ruff, black and mypy report no new findings against the baseline measured at T002; pytest passes with `scanner/` coverage at least 80%.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependencies)
- Field citations use the form `data-model.md` `Entity.field`

## Phase 1: Setup

- [X] T001 Create the package skeleton: `scanner/web/__init__.py` (empty), `scanner/web/static/` folder, the shim `web.py` at the repository root (same shape as `film.py`, importing `main` from `scanner.web.cli`), the `scan-ui = "scanner.web.cli:main"` script and `[tool.setuptools.package-data]` entry `"scanner.web" = ["static/*.html"]` in `pyproject.toml`
- [X] T002 Record the lint baseline (finding counts and per-file lists for `ruff check .`, `black --check scanner tests`, `mypy scanner`) and run `pytest -q` as the starting point; keep the lists for T033

---

## Phase 2: Foundational (blocks all stories)

- [X] T003 [P] Add web constants to `scanner/config.py`: default port 8765, port range 1024 to 65535, request body limit 64 KB, raw sidecar display limit 2 MB, film name maximum 100 characters, polling hint 1 s (documented in `contracts/http-api.md`)
- [X] T004 [P] Create `tests/test_web_library.py`: listing of a temp folder with mixed-case extensions, sub-folder videos with and without recursion, sorted order and ids `v01`, `v02`, ...; state `analyzed` only when a readable sidecar exists; length from the sidecar when analyzed, from a patched probe otherwise, null when the probe fails; the probe cache is reused when path and modification time are unchanged; non-Latin and space names; empty folder gives an empty list; unsupported files ignored
- [X] T005 [P] Create `tests/test_web_server.py` against a real server on an ephemeral port with a fake job manager: wrong `Host` gives 403; missing or wrong `X-Token` gives 401; `GET /` accepts `?t=`; a POST with a foreign `Origin` gives 403; a body over the limit gives 413; malformed JSON gives 400; unknown route 404; error bodies are `{"error": ...}`; the server binds only `127.0.0.1`
- [X] T006 [P] Create `tests/test_web_jobs.py` with a fake process launcher: only one running job (second start raises a "busy" error naming the running job); the last job stays readable after finishing; cancel terminates the child and ends in `cancelled`; a launcher that cannot start the child ends in `failed` with a message; the temp scenario file is removed on every ending; shutting the manager down terminates a running child; no scenario text appears in log records at INFO or above
- [X] T007 [P] Create `tests/test_web_cli.py`: `--folder` must exist; `--output-dir` inside `--folder` is refused; port outside the range refused; the start-up output prints the tokenised URL and the Ctrl-C hint; `--no-browser` suppresses opening; the default output directory is `<folder>_films`; Ctrl-C ends with exit 0 and shuts the manager down
- [X] T008 Create `scanner/web/library.py` with `list_videos(folder, recursive, probe)`: discovery with the same rule as `scan`, results ordered by name with `data-model.md` `SourceVideo.id`, `SourceVideo.name`, `SourceVideo.size_bytes`, `SourceVideo.duration_seconds` and `SourceVideo.state` (`not_analyzed` or `analyzed` here; job states are overlaid later), a probe cache keyed by path and modification time, and a small thread pool for probing (depends on T003, T004)
- [X] T009 Create `scanner/web/jobs.py` with the `Job` dataclass (`data-model.md` `Job.id`, `Job.kind`, `Job.state`, `Job.stage`, `Job.started_at`, `Job.finished_at`, `Job.message`) and `JobManager`: start one job through an injected launcher, expose the current or last job, cancel, shut down, scenario temp-file handling in a private temp directory; no job logic for analyze or film yet (depends on T006)
- [X] T010 Create `scanner/web/server.py` with the request handler, routing table, JSON helpers, `Host`/token/`Origin` checks, body limit, `GET /` serving `static/index.html` and `run_server(...)` binding `127.0.0.1` only (depends on T005, T008, T009)
- [X] T011 Create `scanner/web/cli.py` (click command `scan-ui` per `contracts/cli.md`: option validation, default output directory, token generation, start-up output, browser opening, Ctrl-C shutdown) and a minimal `scanner/web/static/index.html` containing the page shell (header, empty sections for videos, details and film, shared fetch helper that sends the token) (depends on T007, T010)

**Checkpoint**: `scan-ui --folder X` serves an authenticated empty page.

---

## Phase 3: User Story 1 - See my videos and analyze them (Priority: P1) MVP

**Goal**: list the videos with their state and analyze the unanalyzed ones from the page with live progress.

**Independent Test**: folder with three videos, one analyzed: three rows with correct states; Analyze runs only the other two, each ends done or failed; a usage-limit run keeps finished videos and leaves the rest not analyzed.

### Tests for User Story 1

- [X] T012 [P] [US1] Update `tests/test_web_jobs.py` for analyze jobs with a fake child that emits `scan`-style lines: `Processing <path> ...` moves a video to `analyzing`, `Skipping` leaves it analyzed, unstarted videos are `waiting`; at exit the sidecar's existence decides `analyzed` or `failed`, with the last `ERROR` line as the reason; exit 2 gives `stopped_usage_limit` with finished videos kept and the rest `not_analyzed`; exit 1 gives `failed` for the job but other videos keep their results; progress counts `done` of `total`; argv is `scan --folder ... --vision-backend claude-cli` plus `--recursive` when set, no shell, `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` not passed through
- [X] T013 [P] [US1] Update `tests/test_web_server.py`: `GET /api/videos` returns folder, output directory and the listing with job states overlaid; `POST /api/analyze` returns 202 with the job, 409 while a job runs, and 400 when nothing needs analyzing; `GET /api/job` returns the current or last job or null; `POST /api/job/cancel` returns the cancelled job and 409 when none runs; videos listing refreshes on each call

### Implementation for User Story 1

- [X] T014 [US1] Update `scanner/web/jobs.py`: analyze job: build the `scan` argv, run it as a child (stdout and stderr merged), parse its lines into per-video states, set `data-model.md` `Job.progress`, `Job.videos`, `Job.stage` and the final `Job.state` from the exit status and sidecar existence, with `SourceVideo.state` and `SourceVideo.error` values for each video in `Job.videos` (depends on T009, T012)
- [X] T015 [US1] Update `scanner/web/server.py`: routes `GET /api/videos`, `POST /api/analyze`, `GET /api/job`, `POST /api/job/cancel` per `contracts/http-api.md`, overlaying running-job states on the listing (depends on T010, T013, T014)
- [X] T016 [US1] Update `scanner/web/static/index.html`: the video table (name, size, length, state badge), Refresh and Analyze buttons, progress bar and message, 1 s polling of `/api/job` while a job runs and once on load (so a reloaded page shows the running job), Cancel button, disabled Analyze while running, empty-folder message (depends on T011, T015)

**Checkpoint**: User Story 1 works end to end and is testable on its own.

---

## Phase 4: User Story 2 - Read the analysis of each video (Priority: P2)

**Goal**: click a video to read its description, events, transcript and raw sidecar; analyze one selected video.

**Independent Test**: an analyzed video shows content matching its sidecar; an unanalyzed one shows a clear message and an Analyze-this-video action; an unreadable sidecar shows an error and the page keeps working.

### Tests for User Story 2

- [X] T017 [P] [US2] Update `tests/test_cli.py`: `scan --only PATH` (repeatable) processes only those videos; a path that is not a supported video inside `--folder` gives `ERROR: --only <path> is not a supported video inside <folder>` and exit 1 before any work; without `--only` behaviour is unchanged
- [X] T018 [P] [US2] Update `tests/test_web_library.py`: `read_sidecar_view` returns the fields of `data-model.md` `SidecarView.description`, `SidecarView.model`, `SidecarView.analyzed_at`, `SidecarView.events`, `SidecarView.transcript` and `SidecarView.raw`; raw text over 2 MB is cut with a note; missing sidecar returns None; malformed sidecar raises a clear error
- [X] T019 [P] [US2] Update `tests/test_web_server.py` and `tests/test_web_jobs.py`: `GET /api/videos/<id>/sidecar` returns 200, 404 for not analyzed or unknown id, 422 with a message for an unreadable sidecar; `POST /api/analyze` with `{"video": id}` builds an argv with `--only` for that video, rejects unknown ids with 404 and already analyzed videos with 400

### Implementation for User Story 2

- [X] T020 [US2] Update `scanner/cli.py`: add the repeatable `--only` option with the validation and message of `contracts/cli.md`, limiting the discovered list (depends on T017)
- [X] T021 [P] [US2] Update `scanner/web/library.py`: add `read_sidecar_view(path)` building the `SidecarView` fields of T018 from the sidecar file (depends on T018)
- [X] T022 [US2] Update `scanner/web/jobs.py` and `scanner/web/server.py`: the sidecar route, and single-video analyze through `--only`, with the status codes of T019 (depends on T019, T020, T021)
- [X] T023 [US2] Update `scanner/web/static/index.html`: selecting a row opens a details pane with description, timed events table, transcript, and a toggle for the raw sidecar; unanalyzed rows show the message and an Analyze-this-video button; error messages shown inline (depends on T016, T022)

**Checkpoint**: User Stories 1 and 2 both work independently.

---

## Phase 5: User Story 3 - Write a scenario and make the film (Priority: P3)

**Goal**: scenario text box, target length, Make film (or plan only), stage progress, the plan table, a playable and downloadable film, overwrite confirmation.

**Independent Test**: with analyzed videos, a scenario starts a film job that ends with a plan and a playable film; an empty scenario is refused; plan only gives a plan and no film and can then be built; an existing name asks for confirmation.

### Tests for User Story 3

- [X] T024 [P] [US3] Update `tests/test_web_jobs.py`: film request validation for `data-model.md` `FilmRequest.scenario`, `FilmRequest.target_seconds`, `FilmRequest.max_parts`, `FilmRequest.name`, `FilmRequest.plan_only`, `FilmRequest.from_plan` and `FilmRequest.overwrite` (accepted at each boundary, rejected just outside, `from_plan` excludes `scenario` and `plan_only`, names with separators or `..` rejected); film argv uses `--scenario-file` with a private temp file and `--output` inside the output directory, adds `--force` only when `overwrite` is true, `--plan-only`, `--plan` as requested; stage moves from `planning` to `rendering` at the `Plan saved:` line; exit 0 fills `Job.result` from the plan file; exit 2 gives `stopped_usage_limit`; exit 1 gives `failed` with the command's message; no film offered after a failure
- [X] T025 [P] [US3] Update `tests/test_web_server.py`: `POST /api/film` gives 202, 400 naming the field, 409 `exists` with the names when a film or plan exists and `overwrite` is false, 400 `No analyzed videos. Analyze first.` and 409 while another job runs; `GET /api/films` lists films with plan names; `GET /api/films/<name>/plan` returns the plan JSON; `GET /films/<name>` serves the file with correct type, a 206 for a Range request, `?download=1` sets an attachment header, and names with `/`, `\`, `..` or a leading dot give 404
- [X] T026 [US3] Update `scanner/web/library.py` and `tests/test_web_library.py`: write the test first, then `list_films(output_dir)` returning each film's name, plan name (or null), size and modification time, ignoring `.partial.mp4` files (depends on T003)
- [X] T027 [US3] Update `scanner/web/jobs.py`: `validate_film_request` per T024 and the film job (argv, private temp scenario file removed at every ending, stage tracking, `Job.result`, usage-limit and failure handling), with `Job.progress` left null for film jobs (depends on T014, T024)
- [X] T028 [US3] Update `scanner/web/server.py`: routes `POST /api/film`, `GET /api/films`, `GET /api/films/<name>/plan` and `GET /films/<name>` with Range and download support, name checks and the overwrite-confirmation response (depends on T015, T025, T026, T027)
- [X] T029 [US3] Update `scanner/web/static/index.html`: the film section (scenario text area with character counter, target length, film name, plan-only checkbox, Make film button disabled without analyzed videos), stage display, plan table (video, start, end, reason), a video player with a download link, a list of earlier films, a Build-from-this-plan button, and an overwrite confirmation dialog (depends on T023, T028)

**Checkpoint**: All user stories independently functional.

---

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T030 Update `README.md`: the `scan-ui` command and options, what the page does and does not do, the security model (localhost only, token, Host check), where films and plans go, the `scan --only` option, limits (stage-level film progress, terminal-started jobs not shown), and the project structure for `scanner/web/`
- [ ] T031 Run quickstart steps 1 to 6 against the real library in `/Users/Serhiy_Piddubchak/Documents/video` with a real browser, including the `curl` Host and token checks, a cancelled render leaving no `.partial.mp4`, and unchanged source checksums
- [X] T032 Measure list time and state-update delay for a synthetic 50-video folder (SC-001, SC-003) and record them in `research.md` and the README
- [X] T033 Compare `ruff check .`, `black --check scanner tests` and `mypy scanner` with the T002 baseline (no new findings), run `pytest --cov=scanner` (at least 80%), and record the counts for the PR description

---

## Dependencies & Execution Order

- Phase 1 first. Phase 2 blocks all stories: tests T004 to T007 before T008 to T011; T008 after T003 and T004; T009 after T006; T010 after T005, T008, T009; T011 after T007 and T010.
- US1 (T012 to T016) needs Phase 2. US2 (T017 to T023) needs US1's server and page (T015, T016) but its `scan --only` work (T017, T020) is independent. US3 (T024 to T029) needs US1 (T014, T015) and the page of US2 for layout (T023).
- Within a story: tests, then jobs/library, then server, then page. Tasks touching `jobs.py`, `server.py` or `index.html` are sequential across stories.
- Polish after all stories.

### Parallel opportunities

- Phase 2: T003 to T007 together.
- US1: T012 and T013 together.
- US2: T017, T018 and T019 together; T020 and T021 together.
- US3: T024 and T025 together.

## Implementation Strategy

- **MVP**: Phases 1 to 3 (list, analyze with live progress). Stop and validate with quickstart steps 2 and 3.
- **Increment 2**: US2 (read the analysis, analyze one video).
- **Increment 3**: US3 (scenario to film), then Polish.
- Keep the lint baseline rule: new code has no findings; do not reformat untouched files.

---

description: "Task list for the Claude subscription vision backend (claude-cli)"
---

# Tasks: Claude Subscription Vision Backend

**Input**: Design documents from `/specs/001-claude-cli-backend/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/ (cli.md, analyzer-protocols.md, claude-cli-invocation.md), quickstart.md

**Tests**: Included. Constitution principle III and spec FR-014 require tests with every behavioural change. Unit tests mock the `claude` subprocess; no real `claude`, ffmpeg or network. Run with bare `pytest`.

**Organization**: Grouped by user story. All paths are relative to the repository root.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an incomplete task)
- **[Story]**: US1, US2, US3 (maps to spec.md user stories)
- Field citations use `data-model.md` plus the exact `Entity.field`; the canonical constraints live there and are not repeated here.

## Phase 1: Setup

**Purpose**: Baseline and tooling for the coverage gate.

- [X] T001 Run `pytest`, `ruff check .`, `black --check .` and `mypy scanner` on the current branch and note any failures that exist before this feature (no code changes), so later failures can be attributed correctly
- [X] T002 Add `pytest-cov` to the `dev` extras in `pyproject.toml` if it is absent, so the 80% coverage gate from the constitution can be measured with `pytest --cov=scanner`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Shared error types, configuration constants and the batch Protocol that every story uses.

**CRITICAL**: No user story work can begin until this phase is complete.

- [X] T003 [P] Create `scanner/errors.py` with `VisionBackendError`, `UsageLimitReached(VisionBackendError)` and `ClaudeCliSetupError` as defined in `data-model.md` (Errors table); the module imports nothing from `scanner`
- [X] T004 Add `tests/test_errors.py` covering the class hierarchy (`UsageLimitReached` is a `VisionBackendError`; `ClaudeCliSetupError` is not) and that messages round-trip (depends on T003)
- [X] T005 [P] Add Claude defaults to `scanner/config.py`: `DEFAULT_CLAUDE_MODEL`, `CLAUDE_FRAMES_PER_REQUEST`, `CLAUDE_MAX_FRAMES_PER_VIDEO`, `CLAUDE_REQUEST_TIMEOUT_S`, `CLAUDE_PREFLIGHT_TIMEOUT_S`, with values from `data-model.md` `ClaudeCliConfig.model`, `ClaudeCliConfig.frames_per_request`, `ClaudeCliConfig.max_frames_per_video`, `ClaudeCliConfig.request_timeout_s` and `ClaudeCliConfig.preflight_timeout_s`
- [X] T006 [P] Add the `BatchVisionAnalyzer` runtime-checkable Protocol (`describe_frames`) to `scanner/analysis/vision.py` exactly as in `contracts/analyzer-protocols.md`; leave `LLaVAAnalyzer`, `GeminiAnalyzer` and `VisionAnalyzer` unchanged
- [X] T007 Update `tests/test_config.py` to assert the new constants exist with the documented defaults (depends on T005)
- [X] T008 Update `tests/test_analysis_vision.py` to assert `LLaVAAnalyzer` and `GeminiAnalyzer` do NOT satisfy `BatchVisionAnalyzer`, which guards the unchanged-output requirement SC-004 (depends on T006)

**Checkpoint**: Foundation ready; user stories can begin.

---

## Phase 3: User Story 1 - Scan videos using my Claude subscription (Priority: P1) MVP

**Goal**: `scan --vision-backend claude-cli` produces complete sidecars with Claude-written scene and overall descriptions, using local Whisper and OpenCV as before.

**Independent Test**: With the subprocess mocked, a pipeline run on a fake video yields a sidecar with `model` = `claude-cli:sonnet`, N frame events from one batched call and a non-empty description; with the real CLI, quickstart.md step 2 passes.

### Tests for User Story 1

- [X] T009 [P] [US1] Create `tests/test_analysis_claude_cli.py` with a fake runner covering: argv matches `contracts/claude-cli-invocation.md` (flags, `--model`), prompt sent on stdin and naming the temp frame files, cwd is a temp dir containing the frames, `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` absent from the child env, JSON-array `result` parsed into descriptions in order, code-fenced array accepted
- [X] T010 [US1] Extend `tests/test_analysis_claude_cli.py` with: frames split into requests of at most `ClaudeCliConfig.frames_per_request`, `describe_frames([])` makes no request, `describe_video_overall` sends at most 5 evenly spaced frames and returns plain text, `describe_frame` delegates to `describe_frames`, temp dir is removed after success (depends on T009)
- [X] T011 [P] [US1] Update `tests/test_pipeline.py`: with a `BatchVisionAnalyzer` stub, stage 5 makes one `describe_frames` call and builds one `custom` event per frame at the right timestamps; with a plain `VisionAnalyzer` the per-frame loop is unchanged
- [X] T012 [P] [US1] Update `tests/test_cli.py`: `--vision-backend claude-cli` builds `ClaudeCliAnalyzer`, passes model label `claude-cli:sonnet` to `VideoProcessor`, and the default backend path is unchanged

### Implementation for User Story 1

- [X] T013 [US1] Create `scanner/analysis/claude_cli.py` with `ClaudeCliAnalyzer` (injected subprocess runner, `describe_frames`, `describe_frame`, `describe_video_overall`): write frames to a private 0700 temp dir that is removed in `finally`, build the argv and env per `contracts/claude-cli-invocation.md`, split into requests per `data-model.md` `ClaudeCliConfig.frames_per_request`, enforce the `data-model.md` `FrameBatch.frames` size bound, parse the JSON array tolerant of code fences, retry once on parse failure or wrong count, then raise `VisionBackendError` (never return placeholder text); log descriptions at DEBUG only
- [X] T014 [P] [US1] Update `scanner/pipeline.py` stage 5: when the analyzer is a `BatchVisionAnalyzer`, collect the extracted frames and make one `describe_frames` call, then build the events; keep the per-frame loop for other analyzers; log batch descriptions at DEBUG, not INFO (depends on T006)
- [X] T015 [US1] Update `scanner/cli.py`: add `claude-cli` to the `--vision-backend` choices, build `ClaudeCliAnalyzer` with `DEFAULT_CLAUDE_MODEL` unless `--model` is given, and pass `claude-cli:<model>` as the sidecar model label (depends on T013)

**Checkpoint**: User Story 1 works end to end and is testable on its own.

---

## Phase 4: User Story 2 - Stay within my subscription's usage limits (Priority: P2)

**Goal**: Quota use is bounded, and hitting the limit stops the batch cleanly with no placeholder sidecars.

**Independent Test**: A mocked usage-limit response on the third of five videos leaves two complete sidecars, writes nothing for videos three to five, prints the stop message and exits 2; re-running resumes.

### Tests for User Story 2

- [X] T016 [P] [US2] Extend `tests/test_analysis_claude_cli.py`: usage-limit detection (`is_error` with `api_error_status` 429, each text pattern from research R3, non-zero exit with matching stderr) raises `UsageLimitReached` without retry; other errors raise `VisionBackendError`; malformed or wrong-count answers after the retry raise and never return placeholder text
- [X] T017 [P] [US2] Update `tests/test_pipeline.py`: `VisionBackendError` and `UsageLimitReached` from stage 5 or 6 propagate out of `VideoProcessor.process` and `write_sidecar` is not called; ordinary frame-extraction errors are still swallowed as today; `max_vision_frames` evenly subsamples timestamps and is a no-op when `None`
- [X] T018 [P] [US2] Update `tests/test_cli.py`: a `UsageLimitReached` on video 3 of 5 stops the loop, prints `Stopped: Claude usage limit reached after 2 completed video(s). Re-run later to resume.` and exits 2; a plain failure continues the batch and exits 1; all-success exits 0; `--claude-batch-size 0` and `--claude-max-frames 0` are rejected

### Implementation for User Story 2

- [X] T019 [US2] Update `scanner/analysis/claude_cli.py`: add the isolated usage-limit detection function (research R3) and make `ClaudeCliAnalyzer` raise `UsageLimitReached` without retry and `VisionBackendError` for other failures (depends on T013)
- [X] T020 [P] [US2] Update `scanner/pipeline.py`: re-raise `VisionBackendError` from the frame stage's broad `except`, let it propagate from the overall-description stage, and add an optional `max_vision_frames` constructor argument that evenly subsamples frame timestamps (depends on T014)
- [X] T021 [US2] Update `scanner/cli.py`: add `--claude-batch-size` and `--claude-max-frames` with minimum 1, matching `data-model.md` `ClaudeCliConfig.frames_per_request` and `ClaudeCliConfig.max_frames_per_video`; pass the cap to `VideoProcessor`; catch `UsageLimitReached` to stop the loop with the message from `contracts/cli.md`; exit 1 when any video failed and 2 when stopped by a limit (depends on T015, T020)

**Checkpoint**: User Stories 1 and 2 both work independently.

---

## Phase 5: User Story 3 - Clear setup and failure messages (Priority: P3)

**Goal**: A missing or logged-out CLI and hung requests produce actionable messages, and nothing is processed in the setup-failure cases.

**Independent Test**: With a fake runner and `which`, each of the three preflight failures yields its exact message and exit 1 before Whisper loads; a hung request fails only its video.

### Tests for User Story 3

- [X] T022 [P] [US3] Extend `tests/test_analysis_claude_cli.py`: preflight raises `ClaudeCliSetupError` with the documented message for CLI not on PATH, `loggedIn: false`, unparseable status output and a status timeout; a request exceeding the timeout kills the process and raises `VisionBackendError`
- [X] T023 [P] [US3] Update `tests/test_cli.py`: each preflight failure prints its message to stderr and exits 1 without constructing the Whisper model; a timed-out video is counted as failed while the next video is still processed

### Implementation for User Story 3

- [X] T024 [US3] Update `scanner/analysis/claude_cli.py`: add the `check_claude_cli` preflight (`shutil.which`, `claude auth status` JSON `loggedIn`, bounded by `data-model.md` `ClaudeCliConfig.preflight_timeout_s`) and apply `data-model.md` `ClaudeCliConfig.request_timeout_s` to every request, killing the process and raising `VisionBackendError` on expiry (depends on T019)
- [X] T025 [US3] Update `scanner/cli.py`: run the preflight right after option parsing and before the Whisper model loads, mapping `ClaudeCliSetupError` to the stderr message and exit 1 from `contracts/cli.md` (depends on T021, T024)

**Checkpoint**: All user stories independently functional.

---

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T026 Update `README.md`: document the `claude-cli` backend, prerequisites (Claude CLI installed and logged in), the new flags, batching and frame-cap defaults, usage-limit behaviour and resume, the new exit codes (including the change that failed videos now exit 1 on all backends), the privacy note that frames are sent to Anthropic, and a notice that users are responsible for complying with Anthropic's terms for automated subscription use
- [ ] T027 (PARTIAL: batch reliability, token use, Read confinement and end-to-end run done and recorded in research.md R5; burst test, real usage-limit message and the terms check still open) Run the larger spike from research R5 (burst test for requests per Pro window; 5, 8 and 10 frame batches on 3 videos; capture the real usage-limit message), then update the defaults in `scanner/config.py`, the detection patterns in `scanner/analysis/claude_cli.py`, the numbers in `README.md`, and `specs/001-claude-cli-backend/research.md`
- [X] T028 (new code clean; pre-existing repo-wide ruff/black/mypy findings left untouched: ruff 62→60, black 12 files, mypy 13) Run `ruff check .`, `black --check .`, `mypy scanner` and `pytest --cov=scanner`; fix findings and confirm coverage of `scanner/` is at least 80%
- [ ] T029 (PARTIAL: steps 1, 2, 4 and the missing-CLI case of step 3 done; logged-out case, step 5 regression and the Ollama/Gemini backends not run) Run the quickstart.md scenarios 1 to 5 against real videos and confirm the expected outcomes, including that no `vl_`-style temp directories remain after a forced failure

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: none
- **Foundational (Phase 2)**: after Setup; blocks all stories
- **US1 (Phase 3)**: after Foundational; MVP
- **US2 (Phase 4)**: after Foundational; its implementation tasks extend files created in US1 (`claude_cli.py`, `pipeline.py`, `cli.py`), so it follows US1 in practice
- **US3 (Phase 5)**: extends the same three files, so it follows US2
- **Polish (Phase 6)**: after the stories you ship; T027 may run earlier once US1 works, since it only needs the analyzer

### Task-level dependencies

- T004 after T003; T007 after T005; T008 after T006
- T013 after T003, T005, T006; T014 after T006; T015 after T013
- T019 after T013; T020 after T014; T021 after T015 and T020
- T024 after T019; T025 after T021 and T024
- Tests in a story are written before their implementation tasks and should fail first

### Parallel Opportunities

- Phase 2: T003, T005, T006 together
- US1: T009, T011, T012 together; then T013 and T014 together
- US2: T016, T017, T018 together; T019 and T020 together
- US3: T022 and T023 together

### Parallel Example: User Story 1

```text
Task: "Create tests/test_analysis_claude_cli.py (T009)"
Task: "Update tests/test_pipeline.py batch path (T011)"
Task: "Update tests/test_cli.py claude-cli backend (T012)"
# then
Task: "Create scanner/analysis/claude_cli.py (T013)"
Task: "Update scanner/pipeline.py batch stage (T014)"
```

---

## Implementation Strategy

### MVP First (User Story 1 only)

1. Phase 1 and Phase 2
2. Phase 3 (US1)
3. Stop and validate with quickstart.md steps 1 and 2 on one or two videos
4. Do not use on a large library until US2 is done, because a usage-limit hit would otherwise record failures instead of stopping cleanly

### Incremental Delivery

1. Setup + Foundational
2. US1: works on small folders
3. US2: safe on large libraries (limit stop, caps, exit codes)
4. US3: friendly setup errors and timeouts
5. Polish: README, measurements, gates

---

## Notes

- `[P]` tasks touch different files; tasks that edit `claude_cli.py`, `pipeline.py` or `cli.py` across stories are sequential on purpose
- Existing backends (`ollama`, `google`) keep their `"[analysis unavailable]"` behaviour; only `ClaudeCliAnalyzer` raises
- Pre-existing issue, not in this feature's scope: `pipeline.py` logs full descriptions at INFO for all backends, which conflicts with constitution principle V; T014 avoids adding more of it for the batch path

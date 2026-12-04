# Implementation Plan: Claude Subscription Vision Backend

**Branch**: `001-claude-cli-backend` | **Date**: 2026-12-04 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/001-claude-cli-backend/spec.md`

## Summary

Add an opt-in `claude-cli` vision backend that shells out to the headless Claude CLI (`claude -p`) so
a Claude Pro subscription can describe frames and whole videos with no API key and no local model.
Frames are written to a private temp dir, described several per request, and the answer is parsed
as JSON. Unlike the existing backends, this one **raises** on failure instead of returning
`"[analysis unavailable]"`, so the pipeline never writes a placeholder sidecar; a usage-limit error
additionally stops the whole batch. Transcription (faster-whisper) and scene detection (OpenCV)
are untouched. Approach and decisions are in [research.md](research.md).

## Technical Context

**Language/Version**: Python >= 3.10 (existing)

**Primary Dependencies**: no new Python dependencies; external executable `claude` (Claude Code CLI >= the version used in the spike, 2.1.x) invoked via `subprocess`

**Storage**: JSON sidecar files (existing schema, unchanged); transient JPEG files in a temp dir

**Testing**: pytest + pytest-mock; the CLI subprocess is mocked, so no real `claude` or ffmpeg in unit tests

**Target Platform**: macOS (dev) and Ubuntu 22.04 (existing `install.sh`); the user installs and logs in to the CLI themselves

**Project Type**: single-project CLI (`scanner/` package)

**Performance Goals**: <= 5 requests for a 20-scene video at defaults (SC-002); preflight check < 5 s (SC-005); about 5k input tokens per request (FR-005, spike measured about 4.3k)

**Constraints**: per-request timeout (default 120 s); frames per request default 5; frames per video default 20; shared Pro usage limits; no API key in the child process environment

**Scale/Scope**: personal libraries of tens to low hundreds of videos per usage window (to be measured, see research R5)

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | How the plan satisfies it |
|-----------|--------|---------------------------|
| I. Sidecar contract and idempotency | PASS | Schema unchanged; `model` field is the string `claude-cli:<model>`. Failed or limit-stopped videos write no sidecar, so re-runs resume. Atomic write path untouched. |
| II. Layered pipeline | PASS | New `scanner/errors.py` (no imports) and `scanner/analysis/claude_cli.py`; pipeline depends only on the `BatchVisionAnalyzer` Protocol; the subprocess runner is injected so `claude` is reached only from the module that owns it. |
| III. Tests accompany changes | PASS | Test file per new module plus updates to `test_pipeline.py`, `test_cli.py`, `test_config.py`; subprocess mocked. |
| IV. Resilient, bounded processing | PASS with a flagged change | Timeouts, frame caps, temp-dir cleanup in `finally`, actionable preflight errors. Constitution requires the exit status to reflect failures, which today is always 0; the plan makes the CLI exit non-zero when any video failed or the batch was stopped (all backends). |
| V. Observability and safe output | PASS | Logs name video and stage, no descriptions above DEBUG, child env stripped of `ANTHROPIC_API_KEY`, argv list (no shell). |
| Tech constraints | PASS | No new dependency; `ruff`, `black`, `mypy --strict`; README updated; `install.sh` unchanged (CLI is a user prerequisite). |

**Post-design re-check**: unchanged, all PASS. The only Complexity Tracking item is the new
`BatchVisionAnalyzer` Protocol.

## Project Structure

### Documentation (this feature)

```text
specs/001-claude-cli-backend/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── cli.md                    # new/changed CLI surface, exit codes, messages
│   ├── analyzer-protocols.md     # BatchVisionAnalyzer + error contract
│   └── claude-cli-invocation.md  # exact subprocess contract with `claude -p`
└── tasks.md                      # created later by /speckit-tasks
```

### Source Code (repository root)

```text
scanner/
├── errors.py                  # NEW: VisionBackendError, UsageLimitReached, ClaudeCliSetupError
├── config.py                  # CHANGED: Claude defaults (model, batch size, frame cap, timeouts)
├── analysis/
│   ├── vision.py              # CHANGED: add BatchVisionAnalyzer Protocol (existing classes untouched)
│   └── claude_cli.py          # NEW: ClaudeCliAnalyzer, preflight check, response parsing
├── pipeline.py                # CHANGED: batch path, frame cap, re-raise backend errors
└── cli.py                     # CHANGED: 'claude-cli' choice, options, preflight, limit stop, exit codes
tests/
├── test_errors.py             # NEW
├── test_analysis_claude_cli.py# NEW
├── test_pipeline.py           # CHANGED
├── test_cli.py                # CHANGED
└── test_config.py             # CHANGED
README.md                      # CHANGED: backend docs, usage-limit behaviour, terms notice
```

**Structure Decision**: single project, existing layout. The backend lives in its own module
(`analysis/claude_cli.py`) rather than `vision.py` so the subprocess and parsing code does not
bloat the existing file; the Protocols stay in `vision.py`.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Extra `BatchVisionAnalyzer` Protocol | Batching is the main lever for quota use (SC-002) and the per-frame Protocol cannot express it | Calling `describe_frame` per frame would need ~21 requests for 20 scenes; changing the existing Protocol would touch the Ollama and Gemini backends and risk SC-004 |

# Video-Lib Scanner Constitution

## Core Principles

### I. Sidecar Contract & Idempotency
The scanner's sole product is a JSON sidecar `<video>.<ext>.json` written next to each video.
- The sidecar schema (`file`, `duration_seconds`, `analyzed_at`, `model`, `description`,
  `events`, `transcript`) is a public contract. Changes MUST be backward compatible or ship with
  a documented migration and a MAJOR version bump of the tool.
- Event `type` values MUST come from the closed set defined in `scanner/models.py`.
- Sidecars MUST be written atomically (temp file then rename) so an interrupted run never leaves
  a partial file.
- A video with an existing sidecar MUST be skipped and counted as `skipped`; re-running on the
  same folder MUST be safe and cheap.
- The scanner MUST NOT modify, move, or delete source video files.

Rationale: downstream consumers depend on stable, complete files; large libraries are scanned
repeatedly and must not repeat expensive inference.

### II. Layered Pipeline Architecture
Code is organised in layers with one-way dependencies: `cli` → `pipeline` →
`analysis` / `video` / `output` → `models`, `config`, `utils`.
- `models.py` and `config.py` MUST NOT import from other `scanner` layers.
- Analysis modules (`scene`, `speech`, `vision`) MUST NOT depend on the CLI or on each other.
- Vision backends (Ollama, Gemini) MUST be interchangeable behind a common interface; backend
  selection is a configuration concern, not a pipeline concern.
- External systems (ffmpeg, Ollama, Gemini, Whisper, filesystem) MUST be reached only through
  the module that owns them, so every other layer is testable without them.
- Dependencies, contracts, and error states MUST be explicit (typed parameters, dataclasses,
  named exceptions); no hidden global state.

Rationale: keeps business logic unit-testable without GPUs, network, or ffmpeg, and lets
backends change without touching orchestration.

### III. Test Accompanies Every Change (NON-NEGOTIABLE)
- Every behavioural change to `scanner/` MUST be paired with a new or updated test in `tests/`,
  or an explicit justification in the PR description.
- `tests/` mirrors the `scanner/` layout (`scanner/video/probe.py` → `tests/test_video_probe.py`).
- Unit tests MUST NOT require ffmpeg binaries, a running Ollama, network access, or API keys;
  external boundaries are mocked (`pytest-mock`).
- Edge cases and error paths (missing file, corrupt video, no audio track, backend unreachable,
  empty folder) MUST be covered, not only the happy path.
- Tests are run with bare `pytest`.

Rationale: the pipeline wraps slow, flaky external tools; only mocked tests give fast, reliable
regression protection.

### IV. Resilient, Bounded Processing
- A failure on one video MUST NOT abort the batch; it is logged, counted, and reported in the
  final summary, and the process exit status MUST reflect whether any failures occurred.
- Unreachable backends MUST produce a clear, actionable error message (e.g. how to start
  Ollama), not a stack trace.
- Resource use MUST be bounded: frame sampling and worker count are explicit, configurable
  limits (`--workers`, thresholds in `config.py`); frames and audio MUST NOT be accumulated
  unboundedly in memory, and temporary files MUST be cleaned up on success and failure.
- External calls MUST have timeouts or an equivalent bound.

Rationale: scans run unattended over hours on large libraries; one bad file or hung call must
not waste the whole run.

### V. Observability & Safe Output
- Logging goes through `scanner/utils/logging.py` using the standard `logging` module; `print`
  is reserved for the CLI's user-facing summary. `--verbose` enables DEBUG.
- Logs MUST identify the video being processed and the stage; they MUST NOT contain API keys,
  credentials, or full transcript/description content at INFO level or above.
- Secrets (e.g. Gemini API key) MUST come from environment variables, never from code,
  committed files, or CLI arguments echoed to logs.
- User-supplied input (folder path, prompt, model name) MUST be validated at the CLI boundary
  before reaching the pipeline.

Rationale: unattended batch tools are debugged from their logs, and those logs must be safe to
share.

## Technology & Quality Constraints

- Language: Python >= 3.10, packaged via `pyproject.toml` (setuptools); entry point `scan`.
- Tooling is fixed: `click` for CLI, OpenCV for scene detection, ffmpeg for probing/audio,
  faster-whisper for speech. Adding or replacing a core dependency requires a documented
  justification in the PR and an update to `pyproject.toml` and `requirements.txt` together.
- Code MUST meet `ruff` (line length 100), `black`, and `mypy --strict` with no new findings
  versus the baseline defined in "Development Workflow & Quality Gates"; all public functions
  are fully type-annotated.
- Supported platforms: Ubuntu 22.04 LTS (via `install.sh`) and macOS for development.
  `install.sh` and README prerequisites MUST be updated whenever a system dependency changes.
- Complexity MUST be justified: prefer the simplest design that satisfies the requirement
  (YAGNI); no speculative abstractions beyond the vision-backend interface.

## Development Workflow & Quality Gates

- Work is tracked in Jira with the `VL-` prefix; branches and PR titles reference the ticket
  (e.g. `VL-15: add install.sh`). Changes land via pull request, not direct commits to `main`.
- Before opening a PR, `pytest` MUST pass, and `ruff check .`, `black --check .` and
  `mypy scanner` MUST report no new findings versus the baseline.
- The baseline is the set of findings each tool reports on the target branch at the time the PR
  is opened. A finding is new if it is not in that set: compare per tool and per file, not only
  by total count. The PR description MUST state the baseline and the after-change finding count
  for each of the three tools.
- A tool that reports zero findings on the target branch has a zero baseline: any finding it
  reports on the PR is new and MUST be fixed before merge.
- A PR MAY fix baseline findings, but a feature PR MUST NOT bundle unrelated reformatting of
  files it does not otherwise change; baseline cleanup belongs in its own PR.
- Test coverage of `scanner/` MUST be at least 80%; a PR that lowers coverage below the gate
  MUST NOT be merged.
- Changes are kept minimal: no unrelated refactors in a feature PR; existing naming and
  structure conventions are matched.
- User-visible changes (CLI flags, output schema, prerequisites) MUST update `README.md` in the
  same PR.

## Governance

This constitution supersedes other practices and ad hoc preferences for this repository.
- **Amendments**: proposed via PR modifying this file, with rationale and, where a principle
  change affects existing code, a migration plan. Approval by the repository owner is required.
- **Versioning**: semantic. MAJOR for backward-incompatible principle removal or redefinition;
  MINOR for a new principle/section or materially expanded guidance; PATCH for clarifications
  and wording.
- **Compliance review**: every PR review MUST verify compliance with these principles; any
  violation MUST be fixed or recorded with justification in the PR (e.g. a Complexity Tracking
  entry in `plan.md`).
- Runtime guidance for agents lives in `AGENTS.md` and the user's Claude Code configuration;
  where they conflict with this constitution, the constitution wins.

**Version**: 1.1.0 | **Ratified**: 2026-03-23 | **Last Amended**: 2026-12-04

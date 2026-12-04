# Implementation Plan: Export clips for a video editor

**Branch**: `004-export-clips-for-editor` (no git branch created) | **Date**: 2026-12-04 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/004-export-clips-for-editor/spec.md`

## Summary

Add a command, `film-clips`, that reads a finished plan file and cuts each part into its own numbered `.mp4` clip in a
folder, plus a `clips.txt` list. Each clip is a separate ffmpeg run (accurate cut, one common canvas and frame rate per
export, same encoder settings as `film`), written as `.partial.mp4` and renamed after its length is checked. The web
page gets an **Export clips** control (folder box, overwrite confirmation, progress, result list) that starts the
command as a fourth job kind through the existing job runner, so one-job-at-a-time, cancel and token protection are
reused unchanged. No new dependency. See [research.md](research.md).

## Technical Context

**Language/Version**: Python >= 3.10 (existing); plain JavaScript in the existing page

**Primary Dependencies**: none new; reuses `scanner.film.plan_io`, `scanner.film.render` (`choose_canvas`, `run_ffmpeg`, `missing_encoders`), `scanner.video.probe`

**Storage**: reads a plan file and source videos; writes clip files and `clips.txt` into the chosen folder; nothing else

**Testing**: pytest; ffmpeg runner and probe are injected (as in `film.render`); job tests use the existing fake launcher; server tests use the existing ephemeral-port server

**Target Platform**: macOS (dev), Ubuntu 22.04; clips import into VN or any editor that reads H.264/AAC `.mp4`

**Project Type**: single project; new module `scanner/film/clips.py`, new CLI `scanner/film/clips_cli.py` (script `film-clips` in `pyproject.toml`), edits in `scanner/web/{jobs,server,static/index.html}`

**Performance Goals**: 12 parts from 6 videos in under 2 minutes (SC-002), clips of 1 to 60 s encoded at faster than real time on the dev machine

**Constraints**: clip length within 0.2 s of the plan (SC-003); sources untouched (SC-006); no partial clip survives cancel or failure (SC-005); target folder never inside the source folder

**Scale/Scope**: up to 100 parts per plan (existing limit); one export at a time

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | How the plan satisfies it |
|-----------|--------|---------------------------|
| I. Sidecar contract and idempotency | PASS | Sidecars, plans, films and sources are never written or changed. Clips and `clips.txt` are a new output kind, like films; the pending wording amendment (T039 of feature 002, v1.2.0) should list them. Existing files are never overwritten without `--force`. |
| II. Layered pipeline | PASS | `film.clips` depends on `film.plan_io`, `film.render` helpers, `video.probe`, `models`, `config`. The web layer runs the command as a child process; it imports only the pure helpers `read_plan`, `plan_clips` and `existing_outputs` (not the command) to check for existing files before starting and to build the per-clip result. Nothing below imports `web`. |
| III. Tests accompany changes | PASS | `tests/test_film_clips.py`, `tests/test_film_clips_cli.py`, plus additions to the web job and server tests. ffmpeg is injected, so no binary is needed. |
| IV. Resilient, bounded processing | PASS | A failed part does not stop the others; per-clip ffmpeg timeout; `.partial.mp4` removed in `finally`; Ctrl-C / SIGINT stops cleanly; one job at a time. |
| V. Observability and safe output | PASS | Logs name the clip number and source video, not reasons or descriptions above DEBUG. The typed folder is validated at the boundary (non-empty, no NUL, not inside the source folder, relative names stay under the output folder). |
| Tech constraints | PASS | No new dependency; typed; no new ruff, black or mypy findings versus baseline; README updated. |

**Post-design re-check**: unchanged. No gate failures.

## Project Structure

### Documentation (this feature)

```text
specs/004-export-clips-for-editor/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── cli.md
│   └── http-api.md
└── tasks.md             # created by /speckit-tasks
```

### Source Code (repository root)

```text
scanner/
├── config.py                  # + CLIP_* constants
├── film/
│   ├── clips.py               # NEW: names, per-clip argv, export loop, clip list
│   └── clips_cli.py           # NEW: click command `film-clips`
└── web/
    ├── jobs.py                # + `clips` job kind, request validation, `incomplete` state
    ├── server.py              # + POST /api/clips
    └── static/index.html      # + Export clips control and result list
pyproject.toml                 # + film-clips script
tests/
├── test_film_clips.py         # NEW
├── test_film_clips_cli.py     # NEW
├── test_web_jobs.py           # + clips jobs
└── test_web_server.py         # + /api/clips
README.md                      # + section
```

**Structure Decision**: one new module and one new command inside the existing `film` package; the web layer only
starts it as a child process, exactly like `scan` and `film`.

## Complexity Tracking

No constitution violations to justify.

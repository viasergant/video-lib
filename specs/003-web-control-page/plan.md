# Implementation Plan: Web control page for scan and film

**Branch**: `003-web-control-page` | **Date**: 2026-12-04 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/003-web-control-page/spec.md`

## Summary

Add a third command, `scan-ui`, that starts a small local web server and serves one HTML page. The page lists the
videos of one folder, runs the existing `scan` and `film` commands as background jobs (as child processes, so
behaviour, messages and exit codes are exactly the commands'), shows live progress, shows sidecar content, and lets the
user write a scenario, plan, and play the finished film. No new Python dependency: the server uses the standard
library, the page is a single static HTML file with plain JavaScript that polls a small JSON API. The server binds to
`127.0.0.1` only, checks the `Host` header and a per-start access token on every request, and writes only inside the
managed folder (sidecars) and a separate output folder (films and plans). One job runs at a time. See [research.md](research.md).

## Technical Context

**Language/Version**: Python >= 3.10 (existing); browser side: plain JavaScript, no build step

**Primary Dependencies**: none new (`http.server`, `threading`, `subprocess`, `json` from the standard library); existing `scan`/`film` commands, `scanner.output.sidecar`, `scanner.video.probe`

**Storage**: reads sidecars and videos; writes sidecars (through `scan`), films and `<film>.plan.json` (through `film`) and a private temp scenario file; job state is in memory only

**Testing**: pytest; the job runner takes an injectable process launcher; HTTP handlers are tested against a real server on an ephemeral port with a fake job runner; the page's JavaScript is not unit-tested (checked in quickstart)

**Target Platform**: macOS (dev) and Ubuntu 22.04, modern desktop browser

**Project Type**: single-project; new `scanner/web/` subpackage, new `scan-ui` entry point and `web.py` shim

**Performance Goals**: list of 50 videos in under 10 s (SC-001); state change visible within 2 s (SC-003, 1 s polling); sidecar view under 1 s (SC-005)

**Constraints**: localhost only (SC-007); one job at a time; sources read-only; output never inside the scanned folder (a recursive scan would take films for sources); scenario text passed to the child through a private temp file, not argv

**Scale/Scope**: one user, one folder, up to about 50 videos; films of tens of seconds to minutes

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | How the plan satisfies it |
|-----------|--------|---------------------------|
| I. Sidecar contract and idempotency | PASS | Sidecars are written only by `scan` (atomic, skip-if-exists unchanged); the page never edits them. Sources are never modified. Plan file and film follow the 002 rules (that principle's wording amendment is still pending T039 of feature 002). |
| II. Layered pipeline | PASS | `web` is a top layer beside `cli`: `web.server` -> `web.jobs` / `web.library` -> `output.sidecar`, `video.probe`, `models`, `config`. It reaches `scan` and `film` only as child processes, never by importing their CLIs. No lower layer imports `web`. |
| III. Tests accompany changes | PASS | Test file per new module; `scan --only` change has its own tests. |
| IV. Resilient, bounded processing | PASS | Child processes have the commands' own timeouts; a job can be cancelled (child terminated, partial files already removed by the commands' own cleanup); one job at a time bounds resources; request bodies are size-limited; the server shuts down children on exit. |
| V. Observability and safe output | PASS | Logs name job id and stage, never scenario or descriptions above DEBUG; the access token is not logged beyond the start-up URL; paths from the browser are resolved and must stay inside the managed or output folder; all inputs are validated at the HTTP boundary with the same limits as the CLIs. |
| Tech constraints | PASS | No new dependency; fully typed; `ruff`/`black`/`mypy` with no new findings vs baseline; README updated. |

**Post-design re-check**: unchanged. No gate failures.

## Project Structure

### Documentation (this feature)

```text
specs/003-web-control-page/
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
web.py                         # shim: python web.py ... (new)
scanner/
├── cli.py                     # add repeatable --only PATH (changed, small)
├── config.py                  # WEB_* constants (changed)
├── errors.py                  # (unchanged)
└── web/                       # new
    ├── __init__.py
    ├── cli.py                 # click command `scan-ui`
    ├── server.py              # request handler, routing, token/host checks, file serving with ranges
    ├── jobs.py                # JobManager: one job at a time, child process, progress parsing, cancel
    ├── library.py             # list videos with state, read sidecar for display, list films
    └── static/
        └── index.html         # the page (HTML, CSS, JS in one file)
tests/
├── test_web_library.py        # new
├── test_web_jobs.py           # new
├── test_web_server.py         # new
├── test_web_cli.py            # new
└── test_cli.py                # updated for --only
pyproject.toml                 # `scan-ui` script and package data for static/
```

**Structure Decision**: a new `scanner/web/` subpackage keeps the server out of the pipeline layers; `scan` gains one small option so a single video can be analyzed from the page.

## Complexity Tracking

| Item | Why needed | Simpler alternative rejected |
|------|------------|------------------------------|
| Local web server | A static HTML file cannot run ffmpeg or Claude | Static page: impossible; desktop GUI: heavier and not what was asked |
| Child processes instead of importing `scan`/`film` | Same messages and exit codes for free; isolates crashes; cancel is a signal | In-process calls: duplicate CLI orchestration and share a crashing process |
| Access token + Host check | Any website can send requests to `localhost`; the page can spend quota and write files | No check: a visited web page could start jobs |
| `scan --only` | Spec US2 asks to analyze just the selected video | Analyze-all only: contradicts the spec |

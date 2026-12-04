# Data Model: Claude Subscription Vision Backend

The sidecar schema is unchanged. Entities below are in-memory only.

## Sidecar (existing, unchanged)

`VideoAnalysis` keeps `file, duration_seconds, analyzed_at, model, description, events, transcript`.
Only the value of `model` differs for this backend: `claude-cli:<model alias>` (for example `claude-cli:sonnet`).
A sidecar is written only when every vision request for the video succeeded.

## FrameBatch

| Field | Type | Rules |
|-------|------|-------|
| frames | list[str] (base64 JPEG) | 1 to `frames_per_request` items, order = timeline order |
| prompt | str | user prompt plus the fixed frame suffix |

Yields exactly `len(frames)` descriptions; a different count is a parse failure.

## ClaudeCliConfig

| Field | Default | Rules |
|-------|---------|-------|
| model | `sonnet` | passed to `--model` |
| frames_per_request | 5 | integer >= 1 |
| max_frames_per_video | 20 | integer >= 1 |
| request_timeout_s | 120 | > 0 |
| preflight_timeout_s | 5 | > 0 |

## Errors (`scanner/errors.py`)

| Error | Meaning | Handling |
|-------|---------|----------|
| `VisionBackendError` | one request failed (timeout, bad exit, malformed answer after retry) | video counted as failed, no sidecar, batch continues |
| `UsageLimitReached(VisionBackendError)` | subscription limit reported | batch stops, no sidecar for this or later videos, exit 2 |
| `ClaudeCliSetupError` | CLI missing or not logged in (message says which and how to fix) | exit 1 before any video |

## Video scan outcome (state)

`pending -> completed | failed | not_attempted(limit stop)`. Only `completed` has a sidecar, so
`failed` and `not_attempted` videos are retried on the next run.

# Data Model: Web control page

All values are JSON objects exchanged over the API in [contracts/http-api.md](contracts/http-api.md); nothing new is stored on disk except what `scan` and `film` already write.

## SourceVideo (listing item)

| Field | Type | Constraints |
|-------|------|-------------|
| `SourceVideo.id` | string | `v` + zero-padded position in the current sorted listing (`v01`...); valid only for that listing, resolved server-side to a path |
| `SourceVideo.name` | string | file name relative to the managed folder (shows sub-folders when recursive) |
| `SourceVideo.size_bytes` | integer | >= 0 |
| `SourceVideo.duration_seconds` | number or null | > 0 when known; null when it could not be read |
| `SourceVideo.state` | string | `not_analyzed`, `analyzed`, `waiting`, `analyzing`, `failed` (the last three only while/after a job) |
| `SourceVideo.error` | string or null | short reason, only when `state` is `failed` |

## SidecarView

| Field | Type | Constraints |
|-------|------|-------------|
| `SidecarView.description` | string | as in the sidecar |
| `SidecarView.model` | string | as in the sidecar |
| `SidecarView.analyzed_at` | string | ISO 8601 as in the sidecar |
| `SidecarView.events` | list | items with `timestamp_seconds`, `timestamp_formatted`, `type`, `description` |
| `SidecarView.transcript` | list | items with `start`, `end`, `text` |
| `SidecarView.raw` | string | the sidecar file text, at most 2 MB; longer is cut with a note |

## Job

| Field | Type | Constraints |
|-------|------|-------------|
| `Job.id` | string | short random id |
| `Job.kind` | string | `analyze` or `film` |
| `Job.state` | string | `running`, `succeeded`, `failed`, `cancelled`, `stopped_usage_limit` |
| `Job.stage` | string | `analyzing`, `planning`, `rendering` or `done` |
| `Job.started_at` / `Job.finished_at` | string / null | ISO 8601 UTC |
| `Job.progress` | object | `done`, `total` (integers, `done <= total`) for analyze; null for film |
| `Job.message` | string | last user-facing line (summary, error or usage-limit text) |
| `Job.videos` | list | analyze only: `{id, state, error}` per video |
| `Job.result` | object or null | film only: `{plan_name, film_name or null, parts, length_seconds}` |

At most one `Job` has `state = running`.

## FilmRequest (HTTP body)

| Field | Type | Constraints |
|-------|------|-------------|
| `FilmRequest.scenario` | string | trimmed non-empty, at most 4000 characters (same limit as `film`) unless building from a plan |
| `FilmRequest.target_seconds` | number | > 0, default 60 |
| `FilmRequest.max_parts` | integer | 1 to 100, default 12 |
| `FilmRequest.name` | string | `[A-Za-z0-9 _.-]+`, ends with `.mp4`, at most 100 characters, no path separators |
| `FilmRequest.plan_only` | boolean | default false |
| `FilmRequest.from_plan` | string or null | name of a plan file in the output folder; excludes `scenario` and `plan_only` |
| `FilmRequest.overwrite` | boolean | default false; true only after the user confirmed |

## State transitions

`analyze`: `not_analyzed -> waiting -> analyzing -> analyzed | failed`; usage limit leaves unstarted videos `not_analyzed`.
`Job`: `running -> succeeded | failed | cancelled | stopped_usage_limit`.

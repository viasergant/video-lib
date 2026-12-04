# Data Model: Export clips for a video editor

## ClipExportRequest (browser to server, and CLI arguments)

| Field | Type | Rules |
|-------|------|-------|
| `ClipExportRequest.plan_name` | text | Must match an existing `*.plan.json` in the films output folder; same name rules as `FilmRequest.from_plan` (feature 003). |
| `ClipExportRequest.folder` | text | 1 to 300 characters after trimming; no NUL; relative names: each segment non-empty, not `..`, no leading dot, no `\`; resolved folder must not equal, contain or lie inside the source folder. |
| `ClipExportRequest.overwrite` | boolean | Strictly boolean; default false. |

## Clip

| Field | Type | Rules |
|-------|------|-------|
| `Clip.number` | integer | 1-based plan position; zero-padded in the name. |
| `Clip.name` | text | `<NN>_<stem>.mp4`; `NN` has at least 2 digits (3 when the plan has 100 parts); stem limited to 60 characters of `[A-Za-z0-9._-]`. |
| `Clip.source` | path | The part's source video; read only. |
| `Clip.start`, `Clip.end` | seconds | Taken from the plan part. |
| `Clip.length` | seconds | `end - start`; the written file is within 0.2 s of it. |
| `Clip.reason` | text | From the plan; single line in the list file. |
| `Clip.state` | enum | `waiting`, `cutting`, `done`, `failed`. |

## ClipList (`clips.txt`)

Plain text, UTF-8, one line per existing clip in plan order: `name | source file | start | end | length | reason`.
Written atomically after the loop; never lists a clip that is not on disk.

## ExportResult (in the web `Job.result` for kind `clips`)

| Field | Type |
|-------|------|
| `ExportResult.folder` | text (absolute path) |
| `ExportResult.clips` | list of `{number, name, source, start, end, length, state, error}` |
| `ExportResult.total_seconds` | number (sum of finished clips) |
| `ExportResult.incomplete` | boolean |

## Job (extension of feature 003)

New `Job.kind` value `clips`. New terminal `Job.state` value `incomplete` (some clips made, some failed). `Job.progress`
is `{done, total}` counted in clips.

## State transitions (Clip)

`waiting -> cutting -> done` or `cutting -> failed`; on cancel, `cutting` clips are removed and the remaining stay `waiting`.

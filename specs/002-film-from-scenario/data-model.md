# Data Model: Film From Scenario

In-memory entities plus one new file format (the plan file). The sidecar schema is unchanged and only read.

## FilmRequest

| Field | Type | Rules |
|-------|------|-------|
| folder | path | existing directory |
| scenario | str | non-empty after trimming; from `--scenario` or `--scenario-file`, exactly one |
| output | path | file name ending in `.mp4`; parent directory exists; refuse existing file unless force |
| target_seconds | float | greater than 0; default 60 |
| max_parts | int | at least 1; default 12 |
| recursive | bool | default false |
| force | bool | default false |
| plan_only | bool | mutually exclusive with `plan_path` |
| plan_path | path or none | when set, no model is called |

## LibraryVideo

| Field | Type | Rules |
|-------|------|-------|
| id | str | `v01`, `v02`, ... in sorted file-name order; unique per run |
| path | path | absolute |
| duration_seconds | float | from the sidecar; greater than 0 |
| description | str | sidecar overall description |
| frame_events | list | sidecar events of type `custom`, time-ordered |
| speech | list | sidecar transcript segments |

Videos whose sidecar is missing or unreadable are not included and are counted as skipped.

## Part

| Field | Type | Rules |
|-------|------|-------|
| source | path | absolute; an analysed video in the library (or an existing file when loaded from a plan) |
| start | float | at least 0 |
| end | float | greater than `start`; at most the source duration (0.25 s overrun is clamped) |
| reason | str | short text; may be empty when loaded from a hand-edited plan |

Parts from the same source must not overlap.

## EditPlan

| Field | Type | Rules |
|-------|------|-------|
| version | int | 1 |
| scenario | str | copy of the request scenario |
| target_seconds | float | copy of the request value |
| max_parts | int | copy of the request value |
| title | str | free text, not rendered |
| parts | list[Part] | 1 to `max_parts`, in playback order |
| total_seconds | float (derived) | sum of part lengths |

## RenderInfo (probe result)

| Field | Type | Rules |
|-------|------|-------|
| duration_seconds | float | real file duration |
| width, height | int | stored size |
| rotation | int | 0, 90, 180 or 270 (normalised from the display-matrix side data) |
| has_audio | bool | any audio stream |
| hdr | bool | transfer is `smpte2084` or `arib-std-b67` |

Displayed orientation: upright when `rotation` is 90 or 270.

## Errors (`scanner/errors.py`)

| Error | Meaning | Exit |
|-------|---------|------|
| `PlanningError` | no usable plan after the retry | 1 |
| `UsageLimitReached` (existing) | subscription limit hit while planning | 2 |
| `PlanFileError` | plan file unreadable, wrong version, or a part refused at build time (message names the entry) | 1 |
| `RenderError` | ffmpeg failed, timed out, or produced a film of the wrong length | 1 |
| `ClaudeCliSetupError` (existing) | CLI missing or logged out (only when planning) | 1 |

## Run states

`library loaded -> planned (plan file written) -> rendered (film renamed into place)`; `--plan-only` stops after
`planned`; `--plan FILE` starts at `planned`. A failure at any step leaves no film under the output name.

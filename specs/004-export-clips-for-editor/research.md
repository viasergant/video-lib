# Research: Export clips for a video editor

## R1 - Cut method: re-encode each clip

**Decision**: one ffmpeg run per clip with `-ss <start> -t <length> -i <source>`, then scale/pad to the export's common
canvas, 30 fps, `libx264 -crf 20 -preset medium`, `aac 160k`, `+faststart`. Output is `.partial.mp4`, length-checked,
then `os.replace`.
**Rationale**: stream copy can only start at a keyframe, so cuts drift by up to several seconds, which breaks SC-003 and
the plan's meaning. Re-encoding matches `film`, gives uniform clips that sit on one timeline, and keeps rotated phone
footage upright (ffmpeg applies the rotation tag when it decodes).
**Alternatives**: stream copy (fast, inaccurate, mixed formats); copy for keyframe-aligned parts only (inconsistent
results, harder to explain).

## R2 - One canvas per export

**Decision**: reuse `choose_canvas` over the whole plan (1080x1920 when upright parts dominate, else 1920x1080), so all
clips have the same size, like the film would.
**Rationale**: editors such as VN set the project size from the first clip; mixed sizes cause letterboxing surprises.
**Alternatives**: keep each clip's native size (mixed sizes on one timeline).

## R3 - Audio

**Decision**: same as `film`: use the source audio; if the source has none, add silent stereo so every clip has a track.
**Rationale**: editors handle clips with and without sound inconsistently; uniform clips avoid it.

## R4 - Names and list file

**Decision**: `<NN>_<source stem>.mp4`, number zero-padded to at least 2 digits (3 for 100 parts), source stem reduced to
`[A-Za-z0-9._-]` (other characters become `_`), stem cut to 60 characters. List file `clips.txt`, one line per clip:
`name | source file | start | end | length | reason`, written atomically after the loop and listing only clips that exist.
**Rationale**: zero padding makes alphabetical order equal plan order (FR-004); a plain text list is readable anywhere and
needs no format promise. The reason text is single-lined.
**Alternatives**: JSON list (less readable for the user, same information); EDL/FCPXML (out of scope).

## R5 - Overwrite rule

**Decision**: refuse when any clip name the export would write, or `clips.txt`, already exists, unless `--force`. Only
those exact files are replaced; other files in the folder are never touched or deleted.
**Rationale**: FR-006; deleting unknown files in a user-chosen folder would be dangerous.

## R6 - Where the folder may be

**Decision**: CLI: any path, created if missing, refused if it is the source folder or inside it (or contains it).
Web: a relative name goes under the films output folder, each segment checked (no `..`, no leading dot, no backslash);
an absolute path is used as typed. Same inside-source refusal.
**Rationale**: spec FR-002/FR-005. The page is local and token-protected; the real risk is writing among the sources,
which is blocked.

## R7 - Progress and job states

**Decision**: the command prints `Clip <i>/<n>: <name>` before each cut and a final `Clips: <ok> of <n> | Folder: <path>`
line; the web job parses these like it parses `scan` lines. Exit code 0 = all clips made, 1 = failure or some clips
missing (job state `incomplete` when at least one clip was made, else `failed`), 130 on interrupt (job `cancelled`).
**Rationale**: reuses the existing line-parsing job runner and the SIGINT-first cancel that already guarantees cleanup.
**Alternatives**: structured JSON lines (more to build for no gain).

## R8 - Export from the result area (US3)

**Decision**: the page already knows the plan name of a finished plan or film job (`result.plan_name`); the Export
control takes the plan name from a selector filled by `GET /api/films` (plans) and is pre-selected from the result.
**Rationale**: no new routes beyond `POST /api/clips`.

## R9 - Cancel needs a working SIGINT in the children

**Decision**: `scan-ui` restores the default SIGINT handler at start-up.
**Rationale**: found while testing: a server started as a background job inherits "ignore SIGINT", its children inherit it,
and a cancel then ran to completion. The cancel path (SIGINT first, so cleanup runs) needs the children to see it.

# Research: Film From Scenario

Measured on the user's real library (6 iPhone `.MOV` files, HEVC, 1080p, upright via rotation flag) and
the sample `.mp4` in `media_lib/`, with ffmpeg 8.1.1 and Claude Code 2.1.x, on 2026-12-04.

## R1 - Planning model and input

- **Decision**: one text-only `claude -p` request (all tools disabled: `--tools ""`), prompt on stdin, answer
  as a JSON object. Same slim flags as the image backend minus Read.
- **Measured**: 6 videos, footage list 8.4 KB (raw sidecars 28.6 KB), request took 4.3 s with about 4.5k input
  tokens; the answer was valid JSON with 8 parts, all within real bounds, total 38.6 s for a 40 s target.
- **Rationale**: text only is enough (the spec says the model never watches the video) and tools off means
  text embedded in descriptions cannot make the model read local files.
- **Alternatives**: Gemini API (needs key plumbing, nothing gained for v1); Ollama (user excluded it earlier);
  asking for frame-level edits per video (many requests, rejected).

## R2 - Footage list format and size budget

- **Decision**: per video a header `## v03 duration=58.2s`, one summary line (first 400 chars), frame lines
  `[43s] text` (first 140 chars) and speech lines `[17-20s] says: text` (first 120 chars). Short ids instead of paths so
  the model cannot invent or mangle file names.
- **Budget**: 60,000 characters. If exceeded, trim in order: speech lines beyond 6 per video, then frame lines
  thinned evenly to 6 per video (reusing `utils/sampling.subsample_evenly`), then the longest-described videos
  are excluded and reported. About 70 KB is expected for 50 videos, so trimming is the exception.
- **Rationale**: 3.4x smaller than raw JSON, keeps the information the model needs (what happens when, what is said).

## R3 - Answer format, validation and retry

- **Decision**: answer `{"title": str, "parts": [{"video": "v01", "start": number, "end": number, "reason": str}]}`.
  Extract the first JSON object (tolerate code fences and prose). Validate every part (known id, `0 <= start < end <= duration`,
  `end` clamped to the duration when within 0.25 s over, no overlap within one video). Invalid parts are dropped
  with a message each. One corrective request is allowed when no valid part remains, or the part count exceeds the limit,
  or the total length is outside +/-10% of the target; the retry message lists what was wrong.
- **After the retry**: too long -> deterministic trim from the end (shorten the last part, drop trailing parts); too short ->
  keep and warn; still nothing valid -> `PlanningError`, no film.
- **Rationale**: bounds the quota spent (at most 2 requests per run) while meeting SC-003 most of the time.

## R4 - Rendering approach (verified)

- **Decision**: one ffmpeg run. Per part: input `-ss <start> -t <duration> -i <abs path>`, then in the graph
  `trim=duration=D,setpts=PTS-STARTPTS` (video) and `atrim=duration=D,asetpts=PTS-STARTPTS` (audio), then
  `scale=W:H:force_original_aspect_ratio=decrease,pad=W:H:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p` and
  `aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo`, then `concat=n=N:v=1:a=1`. Encode libx264 CRF 20 + AAC 160 kbit/s, `+faststart`.
- **Measured**: without the `trim`/`setpts` lines a 4+2+4 s selection came out at 12.0 s (each cut alone was exact, the combined
  graph was not); with them the film is exactly 10.0 s, video and audio both. An upright iPhone clip (rotation flag -90,
  1920x1080 stored) is auto-rotated by ffmpeg and appears pillarboxed in the landscape canvas, not stretched. 10 s of 1080p
  rendered in about 2 s on the dev machine.
- **Canvas**: 1920x1080, or 1080x1920 when most of the film's duration is upright (decided from the probed rotation).
- **Alternatives**: per-part files then the concat demuxer (more temp files, an extra encode, no gain); `-c copy` cuts
  (cannot normalise formats or cut between keyframes); `-to` instead of `-t` (ambiguous with input seeking).

## R5 - Missing audio

- **Decision**: probe for an audio stream. If absent, feed `anullsrc=r=48000:cl=stereo` (as a lavfi input) trimmed to the part's length so the concat
  stays aligned. Mono audio is upmixed by `aformat`.

## R6 - Safe writing and cleanup

- **Decision**: render to `<name>.partial.mp4` in the output folder, then `os.replace` to the final name only after ffmpeg exits 0
  and the output duration matches the plan within 0.5 s; remove the partial file in `finally` (also on Ctrl-C). Refuse an existing output
  unless `--force`. The plan file is written atomically the same way as sidecars.

## R7 - Plan file and reuse

- **Decision**: JSON, `version: 1`, with the scenario, the target and limit, a title, and parts holding the absolute source path, start,
  end and reason. Building from a plan never calls the model. At build time each source is probed: a missing file or a real duration
  differing from the sidecar duration by more than 0.5 s refuses that part (FR edge case "source changed after analysis").
- **Rationale**: human-readable and editable; absolute paths keep it simple (relocating a library means re-planning or editing paths).

## R8 - Defaults for the open questions

| Question | Decision |
|----------|----------|
| Default target length | 60 s; shown in the summary |
| Default part limit | 12 |
| Library size per request | 60,000-character budget with trimming (R2). Measured 2026-12-04: 6 real videos, 1 request, about 4.5k input tokens, 5.6 s. Synthetic 50 videos (6 real sidecars repeated, so descriptions are repetitive): 72,118 characters untrimmed, 52,468 after trimming speech and frame lines, no video excluded; 2 requests (one corrective retry) of about 21.2k input tokens each, 13 s total, 12 parts, 40.3 s against a 40 s target |
| Reusing a part twice | Not allowed in v1 (overlap rule rejects it) |

## R9 - Known limits

- HDR sources (HLG or PQ transfer) are converted to SDR `yuv420p` without tone mapping and may look flat; the tool warns when it
  sees such a source. All sources in the test library are SDR (bt709).
- Quality of the picture is not judged (text-only planning).
- The planning model may invent a title; it is only stored in the plan file, not drawn on the film.

# video-lib

A command-line tool that scans a folder of video files and generates a JSON sidecar for each one. Each sidecar contains an overall description, a per-event timeline, and a speech transcript produced by combining a LLaVA vision model (via Ollama) with faster-whisper.

---

## Prerequisites

| Requirement | Version | Notes |
|-------------|---------|-------|
| Python | >= 3.10 | |
| ffmpeg | any recent | Must be on `PATH`; used for audio extraction and frame probing |
| Ollama | any recent | Must be running at `http://localhost:11434` before invoking the scanner |
| llava model | any tag | Pull with `ollama pull llava:latest` |

Verify your setup:

```bash
ffmpeg -version
ollama list        # should show llava:latest (or your chosen model)
```

---

## Installation

### Linux (Ubuntu 22.04 LTS)

Run the automated installer (requires `sudo`):

```bash
sudo bash install.sh
```

This installs Python 3.10+, ffmpeg, Ollama, pulls the `llava:latest` model, creates a `.venv` virtualenv, and installs all Python dependencies. Safe to run multiple times.

After installation:

```bash
source .venv/bin/activate
scan --folder /path/to/videos
```

### Basic (run-only)

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install .
```

### Development (includes linters, type-checker, and test runner)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

The `scan` console script is registered in `pyproject.toml` and is available after either install. Alternatively, run `python scan.py` directly from the repo root without installing.

---

## CLI Usage

```
scan --folder PATH [OPTIONS]
```

All flags:

| Flag | Default | Description |
|------|---------|-------------|
| `--folder PATH` | (required) | Directory to scan for video files |
| `--prompt TEXT` | `"Describe what is happening in this video."` | Prompt passed to the vision model for each frame and the overall description |
| `--recursive` | off | Recurse into sub-directories when discovering video files |
| `--vision-backend [ollama\|google\|claude-cli]` | `ollama` | Vision backend (see [Claude subscription backend](#claude-subscription-backend-claude-cli) for `claude-cli`) |
| `--model TEXT` | backend default | Model name for vision inference: an Ollama model (default `llava:latest`), a Gemini model for `google`, or a Claude model alias for `claude-cli` (default `sonnet`) |
| `--claude-batch-size INT` | `5` | `claude-cli` only: frames described per request (minimum 1) |
| `--claude-max-frames INT` | `20` | `claude-cli` only: maximum frames sent to Claude per video (minimum 1) |
| `--whisper-model TEXT` | `base` | faster-whisper model size (`tiny`, `base`, `small`, `medium`, `large`) |
| `--workers INT` | `1` | Number of parallel video-processing workers |
| `--verbose` | off | Enable DEBUG-level logging |

### Examples

Scan a single directory:

```bash
scan --folder /mnt/videos
```

Scan recursively with a custom prompt and a larger Whisper model:

```bash
scan --folder /mnt/videos --recursive \
     --prompt "List every object you see." \
     --whisper-model small
```

Use a different Ollama model and two parallel workers:

```bash
scan --folder /mnt/videos --model llava:13b --workers 2
```

### Exit status

| Exit code | Meaning |
|-----------|---------|
| `0` | Every video was processed or skipped |
| `1` | At least one video failed, or setup failed (for example the Claude CLI is missing) |
| `2` | The run was stopped because the Claude usage limit was reached |

Failed videos get no sidecar, so the next run retries them.

---

## Claude subscription backend (`claude-cli`)

`--vision-backend claude-cli` describes frames with your Claude subscription through the headless Claude CLI (`claude -p`). It needs no API key and no local vision model. Speech transcription still uses faster-whisper and scene detection still uses OpenCV, because Claude has no audio input.

**Prerequisites**

- Claude Code installed, with `claude` on `PATH`.
- Logged in with your subscription: `claude auth login` (check with `claude auth status`).

```bash
scan --folder /mnt/videos --vision-backend claude-cli
scan --folder /mnt/videos --vision-backend claude-cli --claude-batch-size 5 --claude-max-frames 20
```

**How it uses your quota**

- Several frames are described per request (`--claude-batch-size`), and at most `--claude-max-frames` frames are sent per video. At the defaults a video with 20 scenes takes 5 requests: 4 batches plus 1 overall description.
- Requests run with a minimal configuration (image reading only, no settings, MCP servers or saved sessions) to keep each request small.
- `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are removed from the Claude CLI's environment, so requests are not billed to an API account by accident.
- Keep `--claude-batch-size` at 8 or below. In testing, batches of 10 frames made Claude return the wrong number of descriptions, which fails the video after one retry.
- Each request has a 120 second time limit. A video that times out is reported as failed and the scan continues.

**When the usage limit is reached**

The scan stops, prints `Stopped: Claude usage limit reached after N completed video(s). Re-run later to resume.` and exits with code 2. No sidecar is written for the video that hit the limit or for any later video, so nothing is marked done by mistake. Run the same command later: videos that already have sidecars are skipped.

**Privacy and terms**

- Frames from your videos are sent to Anthropic. Do not use this backend on footage you are not willing to share with them.
- Usage counts against your subscription's limits, which are shared with your normal Claude use.
- You are responsible for complying with Anthropic's terms for automated use of a subscription. Check the current terms before running large batches. This backend is experimental.

---

## Making a film from a scenario (`film`)

`film` turns your analyzed videos into a new film. You describe the film in words; Claude reads the description sidecars written by `scan` and chooses which parts of which videos to use; ffmpeg cuts and joins them. Run `scan` on the folder first.

**Prerequisites:** ffmpeg and ffprobe on `PATH`, and Claude Code installed and logged in (`claude auth login`). The Claude CLI is only used while planning.

```bash
film --folder ~/Documents/video --output ~/Documents/trip.mp4 \
     --scenario "Short family trip film: packing, the road in the van, happy moments" \
     --target-seconds 40
```

It writes `trip.plan.json` next to the film and prints a summary such as `Parts: 12 | Length: 36.4s (target 40.0s) | Videos used: 6 of 6 | Skipped (no description): 0`. Also runnable as `python film.py ...`.

| Option | Default | Description |
|--------|---------|-------------|
| `--folder PATH` | required | Folder with analyzed videos |
| `--output FILE` | required | Film to write (`.mp4`); the plan is saved beside it |
| `--scenario TEXT` / `--scenario-file FILE` | | The scenario (give exactly one, unless `--plan` is used). At most 4000 characters |
| `--target-seconds FLOAT` | 60 | Wanted length, greater than 0 |
| `--max-parts INT` | 12 | Maximum number of parts, 1 to 100 |
| `--recursive` | off | Look in sub-folders |
| `--plan-only` | off | Write the plan and stop; no film, no ffmpeg needed |
| `--plan FILE` | | Build from this plan; no planning request is made |
| `--force` | off | Overwrite an existing film or plan file |
| `--model TEXT` | `sonnet` | Claude model alias for planning |
| `--verbose` | off | DEBUG logging |

**Review before rendering.** Run with `--plan-only`, read and edit the plan, then build it:

```bash
film --folder ~/Documents/video --output ~/Documents/trip.mp4 --scenario "..." --plan-only
film --folder ~/Documents/video --output ~/Documents/trip.mp4 --plan ~/Documents/trip.plan.json
```

**Plan file format.** A UTF-8 JSON file, version 1. Parts play in the order listed:

```json
{
  "version": 1,
  "scenario": "Short family trip film",
  "target_seconds": 40.0,
  "max_parts": 12,
  "title": "Family trip",
  "parts": [
    {"source": "/Users/me/Documents/video/IMG_8394.MOV", "start": 0.0, "end": 4.0, "reason": "Packing"}
  ]
}
```

Editing tips: change `start` and `end` (seconds) to trim a part, reorder or delete parts, or add parts of your own; `source` must be an absolute path and `reason` is optional. Before cutting, every part is checked: the file must exist, `0 <= start < end <= the video's real length`, parts of one video must not overlap, and the video must still match its sidecar's length. The first faulty part stops the build and is named by position; no film is written. A part cannot be used twice from the same stretch of a video.

**How the film is made.** One ffmpeg run joins all parts, keeping each part's own sound (a silent track is used for videos with no audio). The canvas is 1920x1080, or 1080x1920 when upright phone clips make up most of the film; other clips are fitted inside it with black bars, never stretched. Output is H.264 + AAC at 30 fps. The film is written to `<name>.mp4.partial.mp4` and renamed into place only when finished and checked, so a failed or interrupted run leaves no partial film. Source videos and sidecars are never modified. An existing film or plan file is never overwritten without `--force`.

**Exit status:** `0` success; `1` any failure (no analyzed videos, no usable plan, faulty plan part, render failure, setup error); `2` the Claude usage limit was reached while planning (no plan and no film are written; try again later).

**Quota and privacy.** Planning is one text request (at most two: one corrective retry when the plan breaks a rule or misses the target length by more than 10%). The request contains your scenario and, for each video, its description, frame descriptions and speech text, so that text is sent to Anthropic. No images or video are sent. The text is limited to 60,000 characters; larger libraries are trimmed (speech lines, then frame lines, then the longest videos are left out, with a warning). Measured: 6 videos took about 4.5k input tokens and 5 seconds; a synthetic 50-video library (72,000 characters, trimmed to 52,000) took 2 requests of about 21k input tokens each and 13 seconds. Scenario text and descriptions are never logged above DEBUG.

**Limits.** Planning reads text only, so it cannot judge how a shot looks. HDR sources (HLG or PQ) are converted to SDR without tone mapping and may look flat; the tool warns when it sees one. Rendering needs ffmpeg with `libx264` and `aac`.

---

## Exporting clips for a video editor (`film-clips`)

A finished film is one flat video. To keep the cuts adjustable in an editor (VN or any editor that imports plain video files), `film-clips` cuts every part of a plan (`<name>.plan.json`, written by `film`) into its own clip:

```bash
film-clips --plan ~/Documents/video_films/trip.plan.json --output-dir ~/Documents/trip-clips
```

The folder then holds `01_<video>.mp4`, `02_<video>.mp4` and so on, numbered in plan order, plus `clips.txt` (one line per clip: name, source video, start, end, length, reason). Import the folder into your editor and place the clips in file-name order.

| Option | Meaning |
|--------|---------|
| `--plan` | The plan file to export (required) |
| `--output-dir` | Folder for the clips; created when missing (required) |
| `--folder` | Your source video folder; the export is refused when `--output-dir` is that folder or inside it |
| `--force` | Replace clip files and `clips.txt` that already exist (nothing else in the folder is touched) |
| `--verbose` | DEBUG logging |

Clips are re-cut (not copied at the nearest keyframe), so each one starts and ends where the plan says, within 0.2 s. All clips of one export share one size (1080x1920 when most of the footage is upright, else 1920x1080), 30 fps, H.264 and AAC; clips without sound get silence. One clip failing does not stop the others: it is reported and the exit status is 1. Source videos are never changed. Exit status: 0 all clips written, 1 refused or at least one clip failed, 130 interrupted.

In `scan-ui` the same thing is the **Export clips for a video editor** section: choose a plan (also plans made with **Plan only**), type a folder name (placed under the films folder) or a full path, press **Export clips**. It asks before replacing existing files, shows progress, can be cancelled, and lists the clips when done.

## Managing everything from a web page (`scan-ui`)

`scan-ui` starts a small page on your own computer that does what `scan` and `film` do, with buttons: it lists the videos in a folder, analyzes them (**Analyze**), shows each video's sidecar (readable view and raw JSON), and turns a scenario you type into a film (**Make film**, or **Plan only** to review the parts first).

```bash
scan-ui --folder ~/Documents/video
```

It prints `Video Library page: http://127.0.0.1:8765/?t=<token>` and opens it in your browser. Press Ctrl-C to stop.

| Option | Meaning |
|--------|---------|
| `--folder` | Folder of source videos (required) |
| `--output-dir` | Where films and plans are written. Default: `<folder>_films` next to the folder. Must not be inside the folder |
| `--port` | Port on `127.0.0.1` (default 8765; `0` picks a free one) |
| `--recursive` | Include sub-folders |
| `--no-browser` | Print the address but do not open the browser |
| `--verbose` | DEBUG logging |

Notes:

- The page uses the `claude-cli` backend, so you must be logged in with `claude auth login`.
- Only one job (analyze or film) runs at a time. **Cancel** stops it and cleans up partial files.
- The page listens on `127.0.0.1` only and requires the random token in the printed address; other computers and other web sites cannot use it.
- `scan` also gained `--only PATH` (repeatable) to process just the named videos; the page uses it for "Analyze this video".

## Output Format

For each video file `<name>.mp4` the scanner writes `<name>.mp4.json` in the same directory.

### JSON schema

```json
{
  "file": "/absolute/path/to/video.mp4",
  "duration_seconds": 142.5,
  "analyzed_at": "2024-06-01T12:00:00Z",
  "model": "llava:latest",
  "description": "A person walks through a park and sits on a bench.",
  "events": [
    {
      "timestamp_seconds": 0.0,
      "timestamp_formatted": "00:00:00",
      "type": "scene_change",
      "description": "Wide shot of an empty park path."
    },
    {
      "timestamp_seconds": 18.4,
      "timestamp_formatted": "00:00:18",
      "type": "speech",
      "description": "Hello, is anyone here?"
    }
  ],
  "transcript": [
    {
      "start": 18.4,
      "end": 20.1,
      "text": "Hello, is anyone here?"
    }
  ]
}
```

`type` in an event is one of: `scene_change`, `speech`, `object`, `custom`.

### Idempotency

The scanner checks for an existing sidecar before processing each video. If `<name>.mp4.json` already exists the file is skipped and counted as `skipped` in the final summary line. Re-running the scanner against the same folder is therefore safe and cheap.

---

## Project Structure

```
video-lib/
├── scan.py                        # Entry-point shim (python scan.py)
├── film.py                        # Entry-point shim (python film.py)
├── web.py                         # Entry-point shim (python web.py)
├── pyproject.toml                 # Build config, dependencies, scripts
├── requirements.txt               # Pinned full dependency lockfile
├── scanner/
│   ├── cli.py                     # Click CLI — argument parsing, orchestration
│   ├── config.py                  # Constants: extensions, model names, thresholds
│   ├── errors.py                  # Backend, planning, plan-file and render errors
│   ├── models.py                  # Dataclasses: VideoAnalysis, Event, TranscriptSegment
│   ├── pipeline.py                # VideoProcessor — ties all stages together
│   ├── film/                      # The film command
│   │   ├── cli.py                 # Click CLI for `film`
│   │   ├── library.py             # Loads sidecars, builds the footage list
│   │   ├── models.py              # FilmRequest, LibraryVideo, Part, EditPlan
│   │   ├── plan_io.py             # Plan file read/write (atomic)
│   │   ├── clips.py               # Cuts plan parts into separate clips + clips.txt
│   │   ├── clips_cli.py           # Click CLI for `film-clips`
│   │   ├── planner.py             # Planning request, answer parsing, length fitting
│   │   ├── render.py              # ffmpeg filter graph and atomic render
│   │   └── validation.py          # Part and build-time checks
│   ├── web/                       # The scan-ui page
│   │   ├── cli.py                 # Click CLI for `scan-ui`
│   │   ├── server.py              # Local HTTP server, token/host checks, API routes
│   │   ├── jobs.py                # Runs scan/film as child processes, progress, cancel
│   │   ├── library.py             # Video list, sidecar view, films list
│   │   └── static/index.html      # The page
│   ├── analysis/
│   │   ├── scene.py               # Scene-change detection via OpenCV
│   │   ├── speech.py              # Speech transcription via faster-whisper + ffmpeg
│   │   ├── vision.py              # Frame/video description via LLaVA (Ollama) and Gemini
│   │   └── claude_cli.py          # Claude CLI (subscription): frame descriptions and text planning
│   ├── output/
│   │   └── sidecar.py             # JSON sidecar read/write (atomic writes)
│   ├── utils/
│   │   ├── logging.py             # Logging setup helper
│   │   ├── sampling.py            # Evenly spaced subsampling helper
│   │   └── time_format.py         # Seconds -> HH:MM:SS formatter
│   └── video/
│       ├── frames.py              # Frame extraction from video
│       └── probe.py               # Video metadata probing via ffmpeg
└── tests/                         # pytest test suite (mirrors scanner/ layout)
```

---

## Troubleshooting

**Claude CLI not found / not logged in**

```
ERROR: Claude CLI not found. Install Claude Code and make sure 'claude' is on PATH.
ERROR: Claude CLI is not logged in. Run 'claude auth login' and retry.
```

Only relevant for `--vision-backend claude-cli`. Install Claude Code, run `claude auth login`, and confirm with `claude auth status`.

**Ollama is not reachable**

```
ERROR: Cannot connect to Ollama at http://localhost:11434: ...
```

Start Ollama with `ollama serve` (or `ollama run llava:latest`) and verify it is listening on port 11434 before running the scanner.

**No video files found**

```
No video files found in the specified folder.
```

Check the folder path and that your files have a supported extension: `.mp4`, `.avi`, `.mkv`, `.mov`, `.wmv`, `.flv`, `.webm`, `.m4v`, `.mpg`, `.mpeg`. If files are in sub-directories, pass `--recursive`.

**Whisper model downloads on first run**

faster-whisper downloads model weights from Hugging Face on first use. Subsequent runs use the cached model. Pass `--whisper-model tiny` for a much faster download if you just want to test.

**Summary shows `failed=N`**

Run with `--verbose` to see the full traceback for each failure. Common causes are corrupt video files or codec issues with ffmpeg.

**ffmpeg not found**

```
FileNotFoundError: [Errno 2] No such file or directory: 'ffmpeg'
```

Install ffmpeg and ensure it is on your `PATH`. On macOS: `brew install ffmpeg`. On Debian/Ubuntu: `sudo apt install ffmpeg`.

# Quickstart: validating the Claude backend

## Prerequisites

- Claude Code CLI installed and logged in with a Pro subscription (`claude auth status` shows `loggedIn: true`).
- ffmpeg on PATH; project installed with `pip install -e ".[dev]"`.
- A folder with two or three short videos.

## 1. Unit tests (no real `claude`)

```bash
pytest
```

Expected: all pass, coverage of `scanner/` >= 80%.

## 2. Happy path

```bash
scan --folder ./media_lib --vision-backend claude-cli
```

Expected: each video gets `<video>.<ext>.json` (for example `clip.mp4.json`) with `"model": "claude-cli:sonnet"`, a non-empty
`description`, `custom` events with Claude text, and a transcript from faster-whisper.
Request count for a 20-scene video is <= 5 (visible at `--verbose`).

## 3. Preflight failures

```bash
PATH=/usr/bin:/bin scan --folder ./media_lib --vision-backend claude-cli   # CLI missing
claude auth logout && scan --folder ./media_lib --vision-backend claude-cli  # not logged in
```

Expected: the messages from [contracts/cli.md](contracts/cli.md), exit 1, no sidecars.

## 4. Resume after interruption

Delete one sidecar, re-run the scan. Expected: only that video is processed; others report `skipped`.

## 5. Regression

```bash
scan --folder ./media_lib --vision-backend google   # or default backend, same output as before
```

## 6. Measurements to record in the README (research R5)

Burst test for requests per Pro window; 5, 8 and 10 frame batches on 3 videos; real usage-limit message.

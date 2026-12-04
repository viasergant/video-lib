# Contract: CLI surface

## `--vision-backend`

Choices become `ollama` (default), `google`, `claude-cli`. Default behaviour is unchanged.

## New options (only meaningful with `--vision-backend claude-cli`)

| Option | Default | Description |
|--------|---------|-------------|
| `--claude-batch-size INT` | 5 | Frames described per request (>= 1) |
| `--claude-max-frames INT` | 20 | Maximum frames sent per video (>= 1) |

`--model` selects the Claude model alias (default `sonnet`). Values < 1 are rejected by click validation.

## Preflight (before the Whisper model loads or any video is touched)

| Condition | Message (stderr) | Exit |
|-----------|------------------|------|
| `claude` not on PATH | `ERROR: Claude CLI not found. Install Claude Code and make sure 'claude' is on PATH.` | 1 |
| not logged in | `ERROR: Claude CLI is not logged in. Run 'claude auth login' and retry.` | 1 |
| status check times out (5 s) | `ERROR: Claude CLI did not respond to 'claude auth status' within 5 seconds.` | 1 |

## Run outcome

Final line: `Done. processed=N, skipped=N, failed=N` (unchanged). When stopped by a limit, an extra line
follows: `Stopped: Claude usage limit reached after N completed video(s). Re-run later to resume.`

| Result | Exit code |
|--------|-----------|
| all videos processed or skipped | 0 |
| at least one failed | 1 (new for all backends) |
| stopped by usage limit | 2 |

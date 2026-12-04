# Contract: invoking `claude -p`

## Command (argv list, never a shell string)

```text
claude -p --output-format json
       --tools Read --allowedTools "Read(./**)"
       --setting-sources "" --strict-mcp-config --disable-slash-commands
       --no-session-persistence
       --system-prompt "You describe images. Be concise."
       --model <alias>
```

- stdin: the prompt, naming the temp files, for example `Use the Read tool to view frame_000.jpg ... frame_004.jpg ... Reply with only a JSON array of 5 strings, in order.`
- cwd: a private temp dir (mode 0700) containing `frame_NNN.jpg`.
- env: parent environment minus `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN`.
- timeout: `request_timeout_s`; on expiry the process is killed and `VisionBackendError` is raised.

## Read confinement (verified)

A blanket `--allowedTools Read` let the model read a file outside the temp dir (spike, 2026-12-04), so
text inside a frame could exfiltrate local files into a sidecar. `--allowedTools "Read(./**)"` with the
temp dir as cwd denies reads outside it and still reads the frames.

## Response envelope used

| Field | Use |
|-------|-----|
| `result` | answer text (JSON array for batches, plain text for overall) |
| `is_error` | true means failure; check usage-limit pattern |
| `api_error_status` | 429 treated as usage limit |
| `usage`, `total_cost_usd` | logged at DEBUG only |

## Preflight

`claude auth status` (JSON) must return `"loggedIn": true`; `shutil.which("claude")` must resolve.
Exit codes and messages are in [cli.md](cli.md).

## Unverified (to confirm in the larger spike)

Exact usage-limit message and status; JSON reliability at 5+ frames.

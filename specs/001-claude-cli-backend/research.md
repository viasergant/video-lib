# Research: Claude Subscription Vision Backend

No `NEEDS CLARIFICATION` remained in the plan; the items below record decisions, plus the three
open questions from the spec as items that need measurement, not design.

## R1 - How to call Claude from the scanner

- **Decision**: `subprocess.run` of `claude -p` with the prompt on stdin, `--output-format json`,
  `--tools Read --allowedTools Read`, `--setting-sources ""`, `--strict-mcp-config`,
  `--disable-slash-commands`, `--no-session-persistence`, a short `--system-prompt`, and `--model`.
  Working directory is the temp dir holding the frames.
- **Rationale**: Verified in the spike: about 4.3k input tokens per call versus about 68k for a default
  call, about 4-6 s for two frames, JSON envelope with `result`, `is_error`, `usage`.
- **Alternatives**: Anthropic API with a key (not what the user wants, separate billing); reusing
  subscription OAuth tokens in our own HTTP client (against Anthropic terms, rejected); Claude
  Agent SDK (adds a dependency and still needs login).
- **Gotcha**: `--add-dir` and `--allowedTools` are variadic and swallow a positional prompt, so
  the prompt is always sent on stdin.

## R2 - Billing path safety

- **Decision**: strip `ANTHROPIC_API_KEY` (and `ANTHROPIC_AUTH_TOKEN`) from the child environment.
- **Rationale**: if a key is present the CLI may bill the API instead of the subscription, which would
  surprise a user who exported a key for another tool. Not verified in the spike; it is a cheap
  precaution, and the preflight reports `authMethod` at DEBUG so the user can confirm `claude.ai`.

## R3 - Detecting a usage limit

- **Decision**: treat a request as "usage limit" when the JSON envelope has `is_error: true` and
  either `api_error_status == 429` or the `result` text matches a case-insensitive pattern
  (`usage limit`, `limit reached`, `rate limit`, `resets at`), or when stderr matches the same
  pattern with a non-zero exit. Any other error becomes a plain `VisionBackendError`.
- **Rationale**: the exact shape was not captured because triggering it burns quota. The pattern
  is isolated in one function with fixtures so it is a one-line fix once the real text is seen.
- **Follow-up**: confirm the real message in the larger spike (see R5) before release.

## R4 - Batch answer format

- **Decision**: ask for a JSON array of exactly N strings in frame order; tolerate code fences and
  surrounding prose by extracting the first top-level JSON array. On parse failure or length
  mismatch, retry once, then raise `VisionBackendError`. The overall description is a separate
  request returning plain text.
- **Rationale**: spike returned clean JSON for 2 frames; reliability at 5 or more is unmeasured, so
  the retry and the strict length check protect sidecar quality.
- **Alternatives**: one request per frame (about 4x quota, rejected); asking for an object keyed by
  file name (more tokens, no real gain once order is checked).

## R5 - Open questions that need measurement

Measured 2026-12-04 with the real CLI (sonnet, one 1080p video, 640 px frames):

| Question | Result |
|----------|--------|
| JSON reliability at 5 or more frames | 5 frames: OK (8.5 s). 8 frames: OK (10.6 s). 10 frames: **failed twice** (model returned 9 descriptions for 10 images). Default stays at 5; README advises 8 or less. |
| Tokens per request (FR-005) | About 5.8k input tokens at 5 frames and about 7k at 8 frames (cache creation + cache read, images included), against about 68k for a default invocation. The "about 5k" target in the spec is really "about 6k at the default batch size". |
| End to end | A 56 s video with 20 frames took 5 requests and about 52 s including Whisper; the sidecar had 20 `custom` events, 7 speech events and a transcript; a re-run skipped it; no temp dirs were left. |
| Requests per Pro window | **Not measured.** A burst test would deliberately exhaust the subscription limit, which is shared with the interactive Claude session, so it was skipped. Measure it deliberately when no other work depends on the quota. |
| Real usage-limit message | **Not captured**, for the same reason. Detection patterns (R3) remain unconfirmed. |
| Anthropic terms on automated subscription use | **Not checked**; needs a manual policy review before release (README carries a responsibility notice). |

### Security finding (S1) - Read was not confined

With `--allowedTools Read` the model read a file outside the temp dir when asked, so text embedded in
a frame could exfiltrate local files into the sidecar. Fixed by `--allowedTools "Read(./**)"` with the
temp dir as cwd: the outside read is denied (`permission_denials`) and frames are still read.
Covered by a unit test on the argv and re-verified against the real CLI.

## R6 - Where failure semantics live

- **Decision**: `ClaudeCliAnalyzer` raises `VisionBackendError` / `UsageLimitReached`. The pipeline
  re-raises these from the frame stage (which currently swallows all exceptions) and does not catch
  them around the overall description. The CLI treats `UsageLimitReached` as batch-stopping and any other
  error as one failed video.
- **Rationale**: the existing contract (`"[analysis unavailable]"` strings) would write
  placeholder sidecars that block re-runs. Keeping it for Ollama and Gemini preserves SC-004.

## R7 - Exit status

- **Decision**: exit 0 on full success, 1 when any video failed, 2 when stopped by usage limit
  (preflight and setup errors stay exit 1 as today).
- **Rationale**: constitution IV. This changes existing behaviour for failed videos on all
  backends (previously always 0); called out in the README and contracts.

## R8 - Frame budget

- **Decision**: new `max_vision_frames` on `VideoProcessor` (None for existing backends); when set,
  timestamps are evenly subsampled to the cap. Defaults: 5 frames per request, 20 per video, so 20
  frames cost 4 batch requests plus 1 overall request (SC-002).

# Contract: analyzer Protocols and errors

```python
@runtime_checkable
class VisionAnalyzer(Protocol):            # existing, unchanged
    def describe_frame(self, frame_b64: str, prompt: str) -> str: ...
    def describe_video_overall(self, sample_frames_b64: list[str], prompt: str) -> str: ...

@runtime_checkable
class BatchVisionAnalyzer(VisionAnalyzer, Protocol):   # new
    def describe_frames(self, frames_b64: list[str], prompt: str) -> list[str]: ...
```

## Rules for `describe_frames`

- Returns exactly `len(frames_b64)` strings, in input order; never returns placeholder text.
- Empty input returns `[]` with no request.
- Splits internally into requests of at most `frames_per_request`.
- Raises `VisionBackendError` on timeout, non-zero exit, unparseable or wrong-length answer (after one retry).
- Raises `UsageLimitReached` when the usage limit is detected; no retry.
- Always removes its temp files before returning or raising.

## Pipeline behaviour

- If the analyzer satisfies `BatchVisionAnalyzer`, stage 5 collects the (capped) frames and makes one `describe_frames` call; otherwise the existing per-frame loop runs unchanged.
- `VisionBackendError` (and subclasses) from stages 5 and 6 propagate out of `VideoProcessor.process` before `write_sidecar`.
- `describe_frame` on `ClaudeCliAnalyzer` delegates to `describe_frames([frame])`, and `describe_video_overall` makes one plain-text request with at most 5 evenly spaced frames, so the class still satisfies `VisionAnalyzer`.

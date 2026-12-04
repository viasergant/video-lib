# Contract: edit plan file (version 1)

Written as `<film name>.plan.json` (UTF-8, indented, written atomically). Meant to be read and edited by hand.

```json
{
  "version": 1,
  "scenario": "A short family trip film: packing, the road, happy moments",
  "target_seconds": 40.0,
  "max_parts": 8,
  "title": "Family road trip",
  "parts": [
    {
      "source": "/Users/me/Documents/video/2024-07-24_00-52-59_IMG_8394.MOV",
      "start": 0.0,
      "end": 5.0,
      "reason": "Opening: bags laid out for packing"
    }
  ]
}
```

## Rules enforced when the file is read

- `version` must be 1; otherwise `PlanFileError("unsupported plan version N")`.
- `parts` is a non-empty list of at most `max_parts` items (when `max_parts` is absent the CLI value applies).
- Each part has an absolute `source` string, numeric `start` and `end`; `reason` is optional.
- At build time, per part: the source file exists; `0 <= start < end <= real duration (+0.25 s clamp)`; its real duration is within
  0.5 s of the sidecar duration when a sidecar exists; no overlap within one source.
- The first failing part stops the build with a message naming its position: `Part 3 (…IMG_8396.MOV): ends at 75.0s but the video is 58.2s long.`
  No film is created.

Unknown extra keys are ignored. Order of `parts` is playback order.

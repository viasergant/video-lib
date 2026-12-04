# Contract: `film` command

```text
film --folder PATH --output FILE (--scenario TEXT | --scenario-file FILE) [OPTIONS]
film --folder PATH --output FILE --plan FILE [OPTIONS]
```

Also runnable as `python film.py ...` from the repository root.

| Option | Default | Description |
|--------|---------|-------------|
| `--folder PATH` | required | Folder with analysed videos (those with `<video>.<ext>.json` sidecars) |
| `--output FILE` | required | Film to write (`.mp4`). The plan is saved next to it as `<name>.plan.json` |
| `--scenario TEXT` | | Scenario text. Exactly one of `--scenario` / `--scenario-file` unless `--plan` is used |
| `--scenario-file FILE` | | Read the scenario from a UTF-8 text file |
| `--target-seconds FLOAT` | 60 | Wanted film length (> 0) |
| `--max-parts INT` | 12 | Maximum number of parts (>= 1) |
| `--recursive` | off | Look for videos in sub-folders |
| `--plan-only` | off | Write the plan file and stop; no film |
| `--plan FILE` | | Build from this plan; no planning request is made; scenario options are not needed |
| `--force` | off | Allow overwriting an existing output file |
| `--model TEXT` | `sonnet` | Claude model alias for planning (same validation as `scan`) |
| `--verbose` | off | DEBUG logging |

Invalid combinations are rejected by click before any work: `--plan` with `--plan-only` or with a scenario option;
neither scenario option without `--plan`; both scenario options.

## Order of work and messages (stderr unless stated)

1. Validate options; refuse an existing output without `--force`: `ERROR: <output> already exists. Use --force to overwrite.`
2. Check `ffmpeg` and `ffprobe` are on PATH (not needed for `--plan-only`): `ERROR: ffmpeg not found. Install ffmpeg and make sure it is on PATH.`
3. Load the library. None found: `ERROR: No analysed videos found in <folder>. Run 'scan --folder <folder>' first.` Some skipped: `WARNING: N video(s) skipped (no description sidecar).`
4. Planning only: Claude CLI preflight (same messages as `scan`), then the planning request(s).
5. Validate parts; print each rejected part: `WARNING: part 4 dropped: ends at 75.0s but v02 is 58.2s long.`
6. Write the plan file.
7. Unless `--plan-only`: probe sources, render, rename into place.

## Summary (stdout)

```text
Plan saved: <name>.plan.json
Film written: <output>
Parts: 8 | Length: 38.6s (target 40.0s) | Videos used: 5 of 6 | Skipped (no description): 0
```

`--plan-only` prints only the first line and the parts count.

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | Any failure: bad plan, no usable plan, render failure, setup error, no analysed videos |
| 2 | Claude usage limit reached while planning (no film; no plan file) |

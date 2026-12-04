# Quickstart: validating the film command

## Prerequisites

- Folder of videos already analysed with `scan` (each has `<video>.<ext>.json`), for example `/Users/me/Documents/video`.
- `ffmpeg` and `ffprobe` on PATH; Claude CLI installed and logged in (only for planning); project installed with `pip install -e ".[dev]"`.

## 1. Unit tests

```bash
pytest
```

Expected: all pass, coverage of `scanner/` >= 80%; no real ffmpeg or Claude process is started.

## 2. Plan only, review, then build

```bash
film --folder ~/Documents/video --output /tmp/trip.mp4 \
     --scenario "Short family trip film: packing, the road in the van, happy moments" \
     --target-seconds 40 --plan-only
cat /tmp/trip.plan.json          # read it, edit a part's start/end if you like
film --folder ~/Documents/video --output /tmp/trip.mp4 --plan /tmp/trip.plan.json
```

Expected: the first command prints the plan path and writes no film; the second makes no planning request and writes
`/tmp/trip.mp4` whose length equals the sum of the parts (+/-0.5 s) and plays start to end with sound.

## 3. One-shot run

```bash
film --folder ~/Documents/video --output /tmp/trip2.mp4 --scenario "..." --target-seconds 40 --force
```

Expected: summary line with parts, length within 10% of 40 s, videos used and skipped.

## 4. Safety checks

- Re-run step 3 without `--force`: refuses with the overwrite message, exit 1, existing film untouched.
- Edit the plan so one `end` is beyond the video length and build: message names that part, exit 1, no film.
- Folder without sidecars: message telling you to run `scan`, exit 1, no planning request.
- Interrupt a build with Ctrl-C: no `.partial.mp4` and no film under the output name.
- `ls` the source folder before and after: only `.plan.json`/output files are new, sources unchanged.

## 5. Look at the film

Open it: upright phone clips appear with black bars at the sides, nothing stretched; sound is continuous across cuts.

## 6. Measurements to record in the README

Planning time and tokens for a larger library (20 to 50 videos) once available; behaviour near the 60,000-character budget.

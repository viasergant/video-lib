# Quickstart: validate clip export

Prerequisites: features 001 to 003 working; at least one analyzed folder; `claude` logged in only if you need a new plan.

1. **Make a plan** (about 5 s):
   `film --folder ~/Documents/video --output /tmp/out/trip.mp4 --scenario "Packing and the road" --plan-only`
2. **CLI export**:
   `film-clips --plan /tmp/out/trip.plan.json --output-dir /tmp/out/clips --folder ~/Documents/video`
   Expect `Clip 1/N ...` lines, a final `Clips: N of N` line, N numbered `.mp4` files and `clips.txt`.
3. **Check** with `ffprobe`: each clip's length is within 0.2 s of its part; all clips share one size; each has audio.
4. **Re-run** the same command: refused with the list of existing files. Add `--force`: succeeds.
5. **Refusals**: `--output-dir ~/Documents/video/clips` is refused (inside the source folder).
6. **Page**: `scan-ui --folder ~/Documents/video`, pick the plan, type a folder name such as `trip-clips`, press Export
   clips. Progress counts up; the result shows the folder and the clip list. Press it again: asked to overwrite.
7. **Cancel**: start an export of a long plan and press Cancel; the folder holds no `.partial.mp4` file.
8. **Editor**: import the folder into VN; the clips in file-name order reproduce the plan.
9. **Gates**: `pytest`, then ruff, black and mypy compared with the baseline (no new findings), coverage at least 80%.

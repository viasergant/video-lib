# Quickstart: validating the web control page

## Prerequisites
Project installed with `pip install -e ".[dev]"`; a folder with a few videos, one already analyzed; ffmpeg and a logged-in Claude CLI for real runs.

## 1. Unit tests
`pytest` — all pass, coverage of `scanner/` >= 80%; no real child process, browser or Claude call.

## 2. Start and list
```bash
scan-ui --folder ~/Documents/video
```
Expected: a URL with a token is printed and the page opens; the table shows every video with size, length and state within 10 s.

## 3. Analyze
Press Analyze: only unanalyzed rows run; each row moves waiting -> analyzing -> analyzed; the button is disabled meanwhile; a second browser tab shows the same state.

## 4. Read the analysis
Click an analyzed row: description, timed events, transcript and raw text appear; click an unanalyzed row: "not analyzed" with an Analyze-this-video button (uses `scan --only`).

## 5. Make a film
Type a scenario (see the README example), target 40 s, press Make film: stages planning -> rendering, then the plan table and a playable, seekable film appear; download works. Try plan only, then build from that plan. Repeat the same name: a confirmation appears before overwriting.

## 6. Safety
- `curl http://127.0.0.1:8765/api/videos` (no token) -> 401; with a wrong `Host` header -> 403.
- From another computer, `http://<your-ip>:8765` does not connect.
- Source videos have unchanged checksums before and after; `ls` shows no `.partial.mp4` after cancelling a render.
- Start a second job while one runs: refused with the running job named.

## 7. Measurements to record in the README
List time for 50 videos; state-update delay while analyzing.

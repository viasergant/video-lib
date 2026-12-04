# Research: Web control page

## R1 - Server technology
- **Decision**: standard-library `ThreadingHTTPServer` with a custom handler; one static HTML file with plain JavaScript and 1 s polling.
- **Rationale**: no new dependency (constitution: core dependency changes need justification); the API is about ten JSON routes; polling meets SC-003 and avoids websockets.
- **Alternatives**: FastAPI/Flask (new dependency, needs an ASGI/WSGI server); websockets/SSE (more code, no benefit at 1 s granularity); Electron/desktop (heavy).

## R2 - Running work: child process vs in-process
- **Decision**: run `scan` and `film` as child processes (`python -c "from scanner.cli import main; main()"` and `python -m scanner.film.cli`), stderr and stdout merged and read line by line.
- **Rationale**: identical behaviour, messages (FR-014) and exit codes; a crash in ffmpeg or Whisper cannot take the server down; cancel is `terminate()`; the commands already clean up partial files in `finally`.
- **Per-video state** comes from `scan`'s existing INFO lines (`Processing <path> ...`, `Skipping ...`) and, authoritatively, from whether the sidecar exists when the child exits. A video that started but has no sidecar at the end is `failed`; the reason is the last `ERROR` line seen.
- **Film stages**: before the `Plan saved:` line it is planning; after it, rendering; the final summary lines become the result. The plan is read from the plan file.
- **Alternatives**: call `VideoProcessor`/`render_film` in threads (duplicates orchestration, loads Whisper in the server process, cancel is hard).

## R3 - Security of a localhost server
- **Decision**: bind `127.0.0.1`; reject any request whose `Host` is not `127.0.0.1:<port>` or `localhost:<port>`; require a random per-start token (header `X-Token` for API calls, `?t=` for the first page load and for film downloads); refuse state-changing requests whose `Origin` is present and not the server's own; limit request bodies to 64 KB.
- **Rationale**: any web page can send requests to `http://localhost:port` and DNS rebinding can fake the Host; the page can spend quota and write files, so it needs an unguessable token. SC-007 (not reachable from other computers) is met by the bind address.
- **Paths**: the browser sends only video ids (index into the current listing) or film names; the server resolves them itself and checks the result lies inside the managed or output folder. No arbitrary path ever comes from the browser.
- **Alternatives**: no token (CSRF hole); basic auth (unnecessary friction for one local user).

## R4 - Where films go
- **Decision**: `--output-dir`, default `<folder>_films` next to the managed folder; created on first use. Film name from the user is validated (letters, digits, space, `-`, `_`, `.`; ends in `.mp4`; no separators).
- **Rationale**: films inside the scanned folder would be picked up as sources by a recursive scan and by the list itself.

## R5 - One job at a time
- **Decision**: `JobManager` holds at most one running job; starting another returns 409 with the running job's description. State of the last job (finished, failed, cancelled) stays available until the next job starts or the server stops.
- **Rationale**: scan uses the whole machine and the shared Claude quota; film needs the sidecars scan produces; also keeps the UI simple. Terminal-started jobs are detected only through the sidecar and output state; a clash is caught by the commands' own checks.

## R6 - Single-video analysis
- **Decision**: add a repeatable `--only PATH` option to `scan` limiting the run to those videos (each must be a supported video inside `--folder`); everything else (skip rule, exit codes) unchanged. The page's "Analyze this video" uses it.
- **Alternatives**: scanning a temp folder with a symlink (hides the real path, breaks sidecar placement).

## R7 - Listing and metadata
- **Decision**: per video: name, size, modification time; length from the sidecar when analyzed, otherwise from `ffprobe` with an in-memory cache keyed by path+mtime, run in a small thread pool. Discovery uses the same rule as `scan` (case-insensitive extension). Names are shown as is (UTF-8).

## R8 - Playing films
- **Decision**: the server serves films from the output folder with `Content-Type: video/mp4` and HTTP Range support so the browser can seek; downloads use the same route with `?download=1`. Films are H.264/AAC, which browsers play.

## R9 - Known limits
- Progress during film rendering is stage-level only (planning, rendering); ffmpeg progress is not parsed in v1.
- A job started from a terminal is not shown as running.
- The page is not tested in a real browser by unit tests; quickstart step 5 covers it by hand.
- Server restarts forget job history (final files remain on disk).

# Contract: HTTP API (localhost)

Every request: `Host` must be `127.0.0.1:<port>` or `localhost:<port>`; API calls carry header `X-Token: <token>`;
`GET /` and film files accept `?t=<token>` instead. Wrong Host: 403. Missing or wrong token: 401. A POST with an `Origin`
header other than the server's own: 403. Bodies are JSON, at most 64 KB. Errors: `{"error": "<message>"}`.

| Method and path | Purpose | Success |
|-----------------|---------|---------|
| `GET /` | the page (HTML) | 200 |
| `GET /api/videos` | `{folder, output_dir, videos: [SourceVideo]}`; refreshes the listing | 200 |
| `GET /api/videos/<id>/sidecar` | `SidecarView`; 404 when not analyzed | 200 |
| `POST /api/analyze` | body `{}` or `{"video": "<id>"}`; starts an `analyze` job | 202 `{job}` |
| `POST /api/film` | body `FilmRequest`; starts a `film` job | 202 `{job}` |
| `GET /api/job` | current or last `Job` (or `{job: null}`) | 200 |
| `POST /api/job/cancel` | terminates the running job | 200 `{job}` |
| `GET /api/films` | `[{name, plan_name or null, size_bytes, modified}]` from the output folder | 200 |
| `GET /api/films/<name>/plan` | the plan file's JSON | 200 |
| `GET /films/<name>[?download=1]` | the film, with Range support | 200 / 206 |

## Rules

- `POST /api/analyze` and `/api/film` while a job runs: 409 `{"error": "A job is already running", "job": ...}`.
- `POST /api/film`: validation errors give 400 with the field named; an existing film or plan with `overwrite = false` gives
  409 `{"error": "exists", "names": [...]}` so the page can ask for confirmation; no analyzed videos gives 400
  `No analyzed videos. Analyze first.`
- `<id>` and `<name>` are looked up server-side; any value not in the current listing or output folder is 404. Names
  containing `/`, `\`, `..` or a leading `.` are 404.
- Usage-limit stop: job `state = stopped_usage_limit`, message from the command.
- Scenario text is never echoed in logs above DEBUG and is handed to `film` through a private temporary file removed
  when the job ends.

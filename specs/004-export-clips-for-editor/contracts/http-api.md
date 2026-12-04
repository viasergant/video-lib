# Contract: HTTP additions for clip export

Same rules as feature 003 (loopback only, `Host` check, `X-Token`, `Origin` check on POST, 64 KB body limit).

| Route | Body / result | Status |
|-------|---------------|--------|
| `POST /api/clips` | body `ClipExportRequest`; starts a `clips` job; result `{job}` | 202 |

**Errors**
- 400 `{"error": ..., "field": "plan_name" | "folder" | "overwrite"}` for validation failures (unknown plan, empty folder, folder inside the source folder, bad type).
- 409 `{"error": "exists", "names": [...]}` when files would be overwritten and `overwrite` is false; nothing started.
- 409 `{"error": "A job is already running", "job": ...}` while another job runs.

**Job for kind `clips`** (via `GET /api/job`): `stage` is `cutting` then `done`; `progress` is `{done, total}`; on a finished
job `result` is `ExportResult` ([data-model.md](../data-model.md)); `state` is `succeeded`, `incomplete`, `failed` or
`cancelled`.

`GET /api/films` (feature 003) now also returns `"plans": [<plan file names>]`, newest first, including plans made with Plan only; the page fills the selector from it; the folder text is never used by the browser as a
path to read, only sent back to the server.

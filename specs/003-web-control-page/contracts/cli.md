# Contract: `scan-ui` command

```text
scan-ui --folder PATH [--output-dir PATH] [--port INT] [--recursive] [--no-browser] [--verbose]
```

Also runnable as `python web.py ...`.

| Option | Default | Description |
|--------|---------|-------------|
| `--folder PATH` | required | Folder of source videos to manage (must exist) |
| `--output-dir PATH` | `<folder>_films` | Where films and plan files are written; must not be inside `--folder` |
| `--port INT` | 8765 | Port on `127.0.0.1` (1024 to 65535); 0 picks a free port |
| `--recursive` | off | Include sub-folders |
| `--no-browser` | off | Do not open the browser |
| `--verbose` | off | DEBUG logging |

Start-up output (stdout): `Video Library page: http://127.0.0.1:8765/?t=<token>` then `Press Ctrl-C to stop.`
Errors (stderr, exit 1): port in use, `--output-dir` inside the folder, folder missing.
Ctrl-C: terminates a running child process, then exits 0.

## `scan` change

New repeatable `--only PATH`: process only these videos. Each must be a supported video inside `--folder`; otherwise
`ERROR: --only <path> is not a supported video inside <folder>` and exit 1. All other behaviour unchanged.

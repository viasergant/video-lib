# Contract: `film-clips` command

```
film-clips --plan PATH --output-dir DIR [--folder DIR] [--force] [--verbose]
```

| Option | Meaning |
|--------|---------|
| `--plan` | Plan file (`*.plan.json`) to export. Required, must exist. |
| `--output-dir` | Folder for the clips and `clips.txt`; created if missing. Required. |
| `--folder` | The source video folder; the export is refused if `--output-dir` equals, contains or lies inside it. Optional; the web page always passes it. |
| `--force` | Replace clip files and `clips.txt` that already exist. |
| `--verbose` | DEBUG logging. |

**Output**: before each clip `Clip <i>/<n>: <name>`; after each success `Written: <name>`; failures as
`ERROR: Clip <i> (<source>): <reason>` on stderr; then `Clips: <ok> of <n> | Length: <seconds>s | Folder: <path>` and, when
the list file exists, `List: <path>`. The refusal for existing files names the first 5 files and the count of the rest.

**Exit codes**: 0 all clips written; 1 invalid input, nothing written (`ERROR: ...`) or at least one clip failed;
130 interrupted. Click usage errors exit 2.

**Refusals (exit 1, nothing written)**: plan unreadable or invalid; a source video missing for every part; folder inside
the source folder; existing files and no `--force` (message lists the names).

Also runnable as `python -m scanner.film.clips_cli`.

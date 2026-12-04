# Contract: rendering

## Preconditions

Plan validated; for every part the source exists, `probe_render_info` succeeded and the real duration matches the sidecar (0.5 s).

## ffmpeg invocation (argv list, no shell, absolute paths)

```text
ffmpeg -hide_banner -loglevel error -y
  -ss <start_0> -t <dur_0> -i <source_0>
  -ss <start_1> -t <dur_1> -i <source_1> ...
  [-f lavfi -i anullsrc=r=48000:cl=stereo]      # only for parts whose source has no audio stream
  -filter_complex <graph> -map [v] -map [a]
  -c:v libx264 -crf 20 -preset medium -pix_fmt yuv420p
  -c:a aac -b:a 160k -movflags +faststart <output>.partial.mp4
```

## Filter graph (per part i, with D = end - start and canvas W x H)

```text
[i:v]trim=duration=D,setpts=PTS-STARTPTS,
     scale=W:H:force_original_aspect_ratio=decrease,pad=W:H:(ow-iw)/2:(oh-ih)/2,
     setsar=1,fps=30,format=yuv420p[vi]
[i:a]atrim=duration=D,asetpts=PTS-STARTPTS,aresample=48000,
     aformat=sample_fmts=fltp:channel_layouts=stereo[ai]
```

For a part without audio, `[k:a]` is taken from the `anullsrc` input (still passed through `atrim=duration=D`).
Final: `[v0][a0][v1][a1]...concat=n=N:v=1:a=1[v][a]`.

The `trim`/`atrim` and `setpts` lines are required: without them a 4+2+4 s selection rendered at 12.0 s (measured).

## Canvas

1920x1080, or 1080x1920 when parts whose displayed orientation is upright (rotation 90/270) make up most of the total duration.
Parts are fitted inside the canvas with black bars; nothing is stretched or cropped. Frame rate 30.

## Result handling

1. ffmpeg exit 0, within `RENDER_TIMEOUT_S` (default 3600 s); otherwise kill it and raise `RenderError`.
2. Probe the partial file: duration within 0.5 s of the sum of part lengths, one video and one audio stream; otherwise `RenderError`.
3. `os.replace(<output>.partial.mp4, <output>)`.
4. The partial file is removed in `finally` (success after rename leaves nothing; failure and Ctrl-C leave no file under either name).

## Warnings (non-fatal)

A source with an HDR transfer: `WARNING: <name> looks like HDR; colours may look flat in the SDR film.`

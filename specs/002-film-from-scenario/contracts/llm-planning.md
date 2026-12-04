# Contract: planning request

## Invocation (text only)

Same as the image backend (`contracts/claude-cli-invocation.md` of feature 001) except **no tools**:

```text
claude -p --output-format json --tools "" --setting-sources "" --strict-mcp-config
       --disable-slash-commands --no-session-persistence
       --system-prompt "You are a precise film editor. Reply with JSON only." --model <alias>
```

- prompt on stdin; cwd is any temporary directory; env without `ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN`;
  timeout `PLANNING_TIMEOUT_S` (default 180 s); usage-limit detection and error classes as for the image backend.
- Verified: a 6-video request took 4.3 s and about 4.5k input tokens.

## Prompt content (in this order)

1. Role and goal: build an edit plan for the scenario.
2. Scenario text (verbatim), target length, maximum number of parts.
3. Rules: use only the listed video ids and times; `0 <= start < end <= duration`; no overlap within one video;
   follow the scenario's story order; reply with the JSON shape below and nothing else.
4. `FOOTAGE:` the list (format below).

## Footage list

```text
## v01 duration=23.1s
Summary: <first 400 chars of the overall description>
[0s] <frame description, first 140 chars>
[17-20s] says: <speech text, first 120 chars>
```

Frame lines come from `custom` events, speech lines from the transcript, both in time order. The list is limited to 60,000 characters (trimming order in research R2).

## Expected answer

```json
{"title": "text", "parts": [{"video": "v01", "start": 0.0, "end": 5.0, "reason": "text"}]}
```

The first JSON object in the reply is used (code fences and surrounding prose tolerated). Numbers may be integers or floats.

## Retry message (at most one)

Sent as a new request containing the original prompt plus a short list of problems (for example `part 4 dropped: v02 is 58.2s long`,
`total length was 95s, wanted about 60s (+/-10%)`, `too many parts: 15, limit 12`) and the instruction to return a corrected full answer.

## Privacy

Descriptions and transcripts of the user's videos are sent to Anthropic (same as the scan backend); documented in the README.
Scenario text and descriptions are never logged above DEBUG.

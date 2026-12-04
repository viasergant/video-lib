# Feature Specification: Film From Scenario

**Feature Branch**: `002-film-from-scenario`

**Created**: 2026-12-04

**Status**: Draft

**Input**: User description: "lets add feature where I run script and using parameters i can specify scenario. llm analyzes it and using json description decudes how to cut and combine video parts with ffmpeg create a film"

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Turn a scenario into a finished film (Priority: P1)

A user has a folder of videos that the scanner has already analyzed (each has a description sidecar). They run one command, giving the folder, a scenario in their own words (for example "a short summer trip film: start with packing, then the road, end with the family laughing in the van") and an output file name. The tool reads the descriptions, decides which parts of which videos to use and in what order, cuts those parts, joins them, and writes a single playable film.

**Why this priority**: This is the whole feature: from a library of analyzed clips to a finished film guided only by a written scenario.

**Independent Test**: Run the command on a folder of three or more analyzed videos with a short scenario. A single video file is produced, it plays from start to end, and every part of it comes from the user's videos.

**Acceptance Scenarios**:

1. **Given** a folder of videos that all have description sidecars, **When** the user runs the command with a scenario and an output name, **Then** one film file is written containing only parts of those videos, in an order that follows the scenario.
2. **Given** the same inputs, **When** the film is produced, **Then** the user's original videos are unchanged.
3. **Given** a scenario that mentions events present in only some of the videos, **When** the film is produced, **Then** the film uses the matching videos and does not include clearly unrelated ones.
4. **Given** videos of different sizes, orientations or frame rates (for example phone clips shot upright and sideways), **When** they are combined, **Then** the film plays as one continuous video without distorted or stretched pictures.

---

### User Story 2 - Review the plan before spending time on rendering (Priority: P2)

A user wants to see what the tool intends to do before it cuts anything, and to avoid asking the planner again when they only want to tweak the result. The tool can stop after producing an edit plan: a readable list of the chosen parts (source video, start, end, short reason). The user can read or hand-edit that plan and later build the film from it without any new planning request.

**Why this priority**: Planning uses a language model, which costs time and subscription quota, and its first result may not be what the user wants. Reviewing and reusing a plan makes the feature practical.

**Independent Test**: Run with the plan-only option and confirm a plan file is written and no film is produced. Edit one part in the plan, run again pointing at the plan, and confirm a film is produced that reflects the edit with no planning request made.

**Acceptance Scenarios**:

1. **Given** the plan-only option, **When** the user runs the command, **Then** a plan file listing each chosen part is written and no film is created.
2. **Given** a saved plan, **When** the user runs the command with that plan, **Then** the film is built from exactly the listed parts and no planning request is made.
3. **Given** a hand-edited plan that refers to a part outside a video's real length or to a missing file, **When** the user builds from it, **Then** the tool refuses with a message naming the faulty entry and creates no film.

---

### User Story 3 - Control the length and size of the film (Priority: P3)

A user can state how long the film should be and how many parts it may use, so a "one minute highlight" does not come back as ten minutes.

**Why this priority**: Improves the result but the feature is useful without it.

**Independent Test**: Request a 60 second film from a library with several minutes of footage and confirm the result is close to 60 seconds.

**Acceptance Scenarios**:

1. **Given** a target length, **When** the film is produced, **Then** its length is within 10% of the target, unless the available footage is shorter, in which case the tool says so.
2. **Given** a limit on the number of parts, **When** the plan is made, **Then** the plan never contains more parts than the limit.
3. **Given** no target length, **When** the film is produced, **Then** a sensible default applies and is shown to the user in the summary.

---

### Edge Cases

- The folder has no videos with description sidecars: the tool stops before any planning request and tells the user to run the scanner first.
- Some videos have sidecars and some do not: only described videos are used, and the tool reports how many were left out.
- The scenario cannot be matched to the footage: the tool reports that, shows what it did find, and does not produce an empty or arbitrary film.
- The planner proposes parts that overlap, run past the end of a video, point to unknown files, or have zero length: invalid parts are rejected or corrected before cutting, and the user is told.
- A video has no audio track: the film still builds, with silence for that part.
- The output file already exists: the tool does not overwrite it unless the user explicitly allows it.
- The run is interrupted or a cut fails part-way: no half-written film is left under the output name, and temporary files are removed.
- The subscription usage limit is reached while planning: the tool stops with a clear message and writes no film; a saved plan is still usable later.
- A source video changed after it was analyzed (different length): the tool detects the mismatch and refuses the affected parts.
- A very long scenario or a very large library: the tool tells the user what it could not consider rather than silently ignoring it.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The user MUST be able to run one command that takes a folder of analyzed videos, a scenario, and an output location, and produces a single film file.
- **FR-002**: The scenario MUST be accepted either as text on the command line or from a text file.
- **FR-003**: The tool MUST plan the film using only the existing description sidecars (descriptions, timeline events, transcripts); it MUST NOT require re-analyzing the videos.
- **FR-004**: The plan MUST be a list of parts, each naming a source video, a start time, an end time and a short reason, in playback order.
- **FR-005**: Before cutting, the tool MUST validate every part: the source exists, times are within the video's real length, the part has positive length, and parts from the same video do not overlap. Invalid parts MUST be dropped or rejected with a message naming each one.
- **FR-006**: The film MUST be assembled only from parts of the user's videos; the source videos MUST NOT be modified, moved or deleted.
- **FR-007**: Parts from videos with different sizes, orientations and frame rates MUST be combined into one film with a consistent picture size and frame rate, without stretching.
- **FR-008**: The film MUST keep the original sound of each part; a part from a video without sound MUST be filled with silence so the film's sound stays in sync.
- **FR-009**: The user MUST be able to stop after planning (plan-only) and receive the plan as a saved, human-readable, editable file.
- **FR-010**: The user MUST be able to build a film from a saved plan with no planning request being made.
- **FR-011**: The user MUST be able to set a target film length and a maximum number of parts; the plan MUST respect the part limit, and the film's length MUST be within 10% of the target when enough footage exists.
- **FR-012**: The tool MUST refuse to overwrite an existing output file unless the user explicitly allows it.
- **FR-013**: A failed or interrupted run MUST NOT leave a partial film under the output name, and MUST remove its temporary files.
- **FR-014**: Planning failures (usage limit reached, unusable answer, backend unavailable) MUST produce a clear message and a non-zero exit status, and MUST NOT create a film.
- **FR-015**: On success the tool MUST print a summary: number of parts, film length, videos used, videos skipped for lack of a description, and the output location.
- **FR-016**: Logs MUST NOT include scenario text or video descriptions at INFO level or above, and no credentials.
- **FR-017**: The README MUST document the command, its options, the plan file format, and how planning uses the user's language-model backend and quota.
- **FR-018**: Unit tests MUST cover plan validation, plan file read and write, length and part-limit handling, and failure cases without running the real language model or the video tool; overall coverage MUST stay at or above 80%.

### Key Entities *(include if feature involves data)*

- **Scenario**: The user's written description of the film they want, plus optional target length and part limit.
- **Source library**: The set of the user's videos that have description sidecars, with each video's length, events and transcript.
- **Edit plan**: An ordered list of parts with a short overall title or summary; can be saved, edited and reused.
- **Part**: One chosen slice of one source video: source, start, end, reason.
- **Film**: The single output video built from the parts.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A user can go from a folder of analyzed videos and a one-sentence scenario to a finished, playable film with a single command.
- **SC-002**: 100% of parts in a produced film lie within the real length of their source video, and 0 source files are altered.
- **SC-003**: When a target length is given and enough footage exists, the film's length is within 10% of the target in at least 9 of 10 test runs.
- **SC-004**: Building from a saved plan makes 0 planning requests and produces the same sequence of parts every time.
- **SC-005**: For a library of up to 50 analyzed videos, a plan is produced in under 2 minutes.
- **SC-006**: In a film combining at least one upright and one sideways clip, no part appears stretched, and audio stays in sync (start and end of each part match within 0.2 seconds).
- **SC-007**: After any failed or interrupted run, no partial film exists under the output name and no temporary files remain.

## Assumptions

- The user has already analyzed the folder with the existing scanner; this feature reads those sidecars and does not analyze videos itself.
- Planning is done by a language model reading text only (descriptions, events, transcripts); it does not watch the videos. Footage quality (focus, framing) is therefore not judged.
- The planning step uses the same language-model backend choice as the scanner, defaulting to the user's Claude subscription backend; backend choice details are decided in planning.
- Cuts are straight cuts between parts; titles, music, transitions and subtitles are out of scope for this version.
- The original sound of each part is kept; mixing in music or voice-over is out of scope.
- A default target length and part limit are chosen when the user gives none, and are shown in the summary.
- The video-processing tool already required by the project is available on the user's machine.
- Output is a single common video file format playable in standard players.

## Open Questions

- What default target length and part limit give good results? This needs trying on real libraries.
- How many videos' descriptions fit in one planning request before the library must be summarized or split? This depends on the chosen language-model backend and needs measurement.
- Should the plan optionally allow reusing the same part twice? Assumed no for this version.

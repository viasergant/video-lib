# Feature Specification: Export clips for a video editor

**Feature Branch**: `004-export-clips-for-editor` (not created; no branch hook is configured)

**Created**: 2026-12-04

**Status**: Draft

**Input**: User description: "make feature with button to generate list of clips to specified folder so I be able to import them in video editor"

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Export the parts of a plan as separate clips (Priority: P1)

I have a film plan (the list of parts chosen for my scenario). In the page I pick that plan, type the folder where I want the clips, and press **Export clips**. The page cuts every part of the plan into its own video file and puts them in that folder, numbered in plan order. I then import the whole folder into my video editor and place the clips on the timeline in that order, adjusting cuts as I like.

**Why this priority**: This is the whole point of the feature. A rendered film is one flat file the editor cannot re-cut; separate clips are what the editor needs.

**Independent Test**: With a plan of five parts and an empty target folder, press Export clips. The folder then holds five playable clip files whose names sort in plan order, and each clip's length matches its part within a fraction of a second.

**Acceptance Scenarios**:

1. **Given** a plan with N parts and a folder I typed, **When** I press Export clips, **Then** the folder contains N clip files named so that alphabetical order equals plan order, and each clip contains only the part's time range from its source video.
2. **Given** an export is running, **When** I look at the page, **Then** I see how many clips are done out of N and can cancel.
3. **Given** the export finished, **When** I read the result, **Then** the page shows the folder, the number of clips and the total length, and I can open the list of clips (name, source video, start, end, length) in order.
4. **Given** the folder already holds clips from an earlier export, **When** I press Export clips, **Then** I am asked before anything is overwritten, and if I decline nothing changes.
5. **Given** one source video of the plan is missing or unreadable, **When** I export, **Then** the page says which part could not be cut, still produces the other clips, and marks the export as incomplete.

---

### User Story 2 - A list file next to the clips (Priority: P2)

Along with the clips, the folder gets a small plain list of the clips in order, with where each one came from. I use it to check my timeline against the plan, or to keep a record of what each clip was for.

**Why this priority**: It makes the folder self-explanatory later, but the clips alone already work in an editor.

**Independent Test**: After an export, the list file exists in the folder, has one line per clip in plan order, and mentions each clip's name, source video, start, end and the reason given in the plan.

**Acceptance Scenarios**:

1. **Given** a finished export, **When** I open the list file, **Then** it has one entry per clip in plan order with name, source video, start, end, length and reason.
2. **Given** an export that was cancelled or incomplete, **When** I open the folder, **Then** the list file only mentions clips that really exist.

---

### User Story 3 - Export straight after making a plan (Priority: P3)

After **Plan only** or **Make film** finishes, the result area offers **Export clips** for that plan directly, with the folder box ready. I do not have to look the plan up again.

**Why this priority**: A convenience on top of the P1 flow, which already works from the list of earlier plans.

**Independent Test**: Finish a Plan only job; the result shows an Export clips control for that plan, and using it produces the same clips as exporting the plan from the plan list.

**Acceptance Scenarios**:

1. **Given** a finished film or plan job, **When** I view the result, **Then** I can export that plan's clips from there.

---

### Edge Cases

- The folder I typed does not exist: it is created. If it cannot be created or written to, I get a clear message and nothing is cut.
- The folder is inside the source video folder: refused, so clips are never mixed with the originals.
- The folder is empty text, or only spaces: refused with a message that names the field.
- The plan has parts that point to videos no longer in the folder: those parts are reported by name; the rest are exported.
- The disk fills up half way: the export stops with a clear message; no half-written clip is left looking like a finished one.
- Another job (analyze, film or export) is already running: Export clips is unavailable until it ends, as for every other action on the page.
- A part is shorter than one second or starts at the very end of its source: it is still exported if it has any length, or reported as skipped if it has none.
- The plan file was edited by hand and is now invalid: the page shows the problem and exports nothing.
- Two parts use the same source video and overlap: each is exported as its own clip.
- Source videos are rotated phone footage: the clips keep the correct orientation in the editor.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Users MUST be able to choose any existing film plan from the page and export its parts as separate video clips.
- **FR-002**: Users MUST be able to type the target folder for the clips in the page. A relative name is placed under the films output folder; a full path is used as typed.
- **FR-003**: Each clip MUST contain exactly one part's time range from its source video, with sound, and MUST be playable in common video editors.
- **FR-004**: Clip file names MUST sort alphabetically in plan order and MUST show the part number and the source video's name.
- **FR-005**: The system MUST NOT write clips inside the folder of source videos, and MUST NOT modify, move or delete the source videos.
- **FR-006**: If the target folder already contains files the export would overwrite, the system MUST ask for confirmation first and change nothing if declined.
- **FR-007**: The system MUST show progress (clips done of total) and allow cancelling; a cancelled export MUST leave no clip that looks complete but is not.
- **FR-008**: A failure on one part MUST NOT stop the others; failed parts MUST be reported by number and source video, and the export MUST be marked incomplete.
- **FR-009**: The system MUST write a list of the exported clips (name, source video, start, end, length, reason) in plan order into the target folder, listing only clips that exist.
- **FR-010**: The export MUST run as one of the page's jobs: only one job runs at a time, and Export clips is unavailable while another job runs.
- **FR-011**: The page MUST show a clear message when the plan is invalid, a source video is missing, or the folder cannot be written.
- **FR-012**: The same export MUST be possible from the command line, so the page holds no behaviour the command line lacks.
- **FR-013**: User-visible changes MUST be described in the README.

### Key Entities

- **Plan**: The existing list of parts chosen for a scenario. The input of the export; never changed by it.
- **Clip**: One exported video file covering one part of the plan; has a number, a name, a source video, a start, an end and a length.
- **Clip list**: A plain file in the target folder describing all exported clips in order.
- **Export job**: One run of the export, with state (running, succeeded, incomplete, failed, cancelled) and progress.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: From a finished plan, I can have a folder of ready clips with at most two actions (type or confirm the folder, press the button).
- **SC-002**: For a plan of 12 parts from 6 videos, the clips are ready in under 2 minutes.
- **SC-003**: Every clip's length differs from its plan part by no more than 0.2 seconds, and sound and picture stay in sync.
- **SC-004**: 100% of exported clips open and play in a common video editor on first import, with correct orientation.
- **SC-005**: After any cancelled or failed export, 0 clip files in the folder are broken or partial.
- **SC-006**: Source videos are byte-for-byte unchanged after any export.
- **SC-007**: Importing the folder and placing clips in file-name order reproduces the plan's sequence with no manual reordering.

## Assumptions

- The editor is VN or a similar one that imports plain video files; it does not need a special project or timeline format.
- The input is an existing plan file, as produced by Plan only or Make film. Exporting straight from a scenario without a plan is out of scope.
- Clips are re-cut so that they start and end exactly where the plan says and play in any editor, rather than copied as-is at the nearest keyframe. This is slower than a plain copy but accurate.
- Clips use one common format and size per export so they sit together on one timeline; rotated footage keeps its upright orientation.
- The page and the command line share the one-job-at-a-time rule and the token protection from the web control page (feature 003).
- A typed folder may be anywhere the user can write; this is acceptable because the page is local, protected by its access token, and refuses folders inside the source video folder.
- Exporting does not change the plan, the film or the sidecars.
- An editable timeline file (EDL or FCPXML for other editors) is out of scope here and can be a later feature.

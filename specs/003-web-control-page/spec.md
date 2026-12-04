# Feature Specification: Web control page for scan and film

**Feature Branch**: `003-web-control-page`

**Created**: 2026-12-04

**Status**: Draft

**Input**: User description: "lets create html page which can manage this tool. it should contain list of source files, button to analyze source files, after analyze i want be able to see sidecar files and content. text box for scenario and button to start processing"

## User Scenarios & Testing *(mandatory)*

### User Story 1 - See my videos and analyze them (Priority: P1)

I start the page from one command, pointing it at a folder of videos. The page shows every source video in that folder with its size, length and whether it has been analyzed yet. One button analyzes the videos that are not analyzed yet, and I watch progress per video (waiting, analyzing, done, failed) without using the terminal.

**Why this priority**: Without analysis nothing else works, and it is the step that is slowest and hardest to follow in a terminal. Listing plus analyzing is a complete first slice.

**Independent Test**: Point the page at a folder with three videos, one already analyzed. The list shows three rows with the correct state. Press Analyze: only the two unanalyzed rows run, each reaches done or failed, and the list then shows all three as analyzed.

**Acceptance Scenarios**:

1. **Given** a folder with videos, **When** I open the page, **Then** I see one row per video with name, size, length (when known) and an analyzed / not analyzed state.
2. **Given** some videos are not analyzed, **When** I press Analyze, **Then** only those videos are processed and each row shows its live state.
3. **Given** an analysis is running, **When** I look at the page, **Then** the Analyze button is disabled and I can see which video is being processed and how many are left.
4. **Given** the Claude usage limit is reached mid-run, **When** the run stops, **Then** the page says so, keeps the finished videos as analyzed and leaves the rest as not analyzed.
5. **Given** one video fails, **When** the run continues, **Then** that row shows failed with a short reason and the other videos still finish.

---

### User Story 2 - Read the analysis of each video (Priority: P2)

After analysis I click a video and read its sidecar: the overall description, the scene and frame descriptions with their times, and the speech transcript. I can also see the raw sidecar text.

**Why this priority**: It lets me judge whether the analysis is good enough to write a scenario from, but the tool works without it.

**Independent Test**: With an analyzed video selected, the description, timed events and transcript appear and match the sidecar file on disk; a video without a sidecar shows a clear "not analyzed" message instead.

**Acceptance Scenarios**:

1. **Given** an analyzed video, **When** I select it, **Then** I see its description, timed events and transcript, and can switch to the raw sidecar text.
2. **Given** a video that is not analyzed, **When** I select it, **Then** I see that it has no analysis yet and an option to analyze just that video.
3. **Given** a sidecar that cannot be read, **When** I select the video, **Then** I see a clear message and the rest of the page keeps working.

---

### User Story 3 - Write a scenario and make the film (Priority: P3)

I type a scenario in a text box, choose the film length, and press a button. The page plans the film, then renders it, showing the stages. When it finishes I see the plan (which parts of which videos, in order, with reasons) and can play or download the film. I can also ask for the plan only, review it, and then build the film from it.

**Why this priority**: It is the end goal, but it builds on the analysis; the command line already covers it, so the page adds convenience rather than new capability.

**Independent Test**: With analyzed videos, enter a scenario and press the button. A film file appears, the plan is shown, and the film can be played in the page. Starting with an empty scenario is refused with a message.

**Acceptance Scenarios**:

1. **Given** analyzed videos and a scenario, **When** I press Make film, **Then** the page shows planning, then rendering, then the finished film and its plan.
2. **Given** an empty or over-long scenario, **When** I press the button, **Then** nothing starts and the page explains why.
3. **Given** no analyzed videos, **When** I open the film section, **Then** it tells me to analyze first and the button is disabled.
4. **Given** I choose plan only, **When** it finishes, **Then** I see the plan without a film and can build the film from that plan.
5. **Given** the output name already exists, **When** I start, **Then** I am asked before it is overwritten.
6. **Given** a planning or render failure, **When** it happens, **Then** the page shows the same message the command would print and no partial film is offered.

---

### Edge Cases

- The folder is empty or has no supported videos: the page says so instead of showing an empty table.
- A video is added or removed while the page is open: a refresh button updates the list without restarting.
- Analysis or film work is already running (started from the page or from a terminal): a second job is not started and the page says why.
- The page is closed or reloaded during a job: the job keeps going, and reopening the page shows its current state.
- A sidecar is very large: its content stays readable and the page stays responsive.
- Someone else on the network tries to reach the page: it is available only from this computer.
- Video names with spaces or non-Latin characters display and work correctly.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The user MUST be able to start the page with one command, naming the folder of videos, and open it in a browser on the same computer.
- **FR-002**: The page MUST list every supported video in the folder (optionally including sub-folders) with name, size, length and analyzed state.
- **FR-003**: The page MUST provide an Analyze button that processes only videos without a sidecar, using the same analysis as the existing `scan` command and its same skip and idempotency rules.
- **FR-004**: The page MUST show live per-video state during analysis (waiting, analyzing, done, failed with reason) and overall progress.
- **FR-005**: The page MUST allow only one analysis or film job at a time and MUST tell the user when a new one is refused.
- **FR-006**: A usage-limit stop MUST be shown as such, with finished videos kept and no sidecar written for unfinished ones.
- **FR-007**: The user MUST be able to open any analyzed video and read its description, timed events, transcript and the raw sidecar text.
- **FR-008**: The page MUST provide a scenario text box, a target length, a Make film button and a plan-only option, applying the same limits and messages as the `film` command.
- **FR-009**: The page MUST show film progress by stage (planning, rendering) and, on success, the plan and the finished film, playable and downloadable from the page.
- **FR-010**: The page MUST show the plan as an ordered list (video, start, end, reason) and MUST allow building a film from a plan that was just produced.
- **FR-011**: The page MUST ask for confirmation before overwriting an existing film or plan, and MUST never overwrite without it.
- **FR-012**: Source videos MUST never be modified or deleted by the page, and sidecars and films MUST be written with the same atomic rules as the commands.
- **FR-013**: The page MUST be reachable only from the computer it runs on, and it MUST only read and write inside the chosen folder and the chosen output location.
- **FR-014**: Failures MUST be shown with the same messages the commands print, and a job's final state MUST survive a page reload while the program is running.
- **FR-015**: The scenario text and video descriptions MUST NOT be written to logs above DEBUG level.
- **FR-016**: The README MUST document how to start the page and what it does and does not do, and unit tests MUST cover the job rules, the listing and the sidecar and film actions.

### Key Entities

- **Source video**: a video file in the chosen folder, with size, length and an analyzed state.
- **Sidecar**: the saved analysis of a video: description, timed events, transcript.
- **Job**: one running or finished analysis or film run, with a kind, a state per step, progress and a final result or error.
- **Scenario request**: scenario text, target length, plan-only choice and output name.
- **Plan**: ordered parts of videos chosen for a film, as already produced by the film command.
- **Film**: the finished video file produced from a plan.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: From starting the page to seeing the video list takes under 10 seconds for a folder of 50 videos.
- **SC-002**: A user can go from the list to a finished film (analyze, write scenario, make film) without using the terminal after the first command.
- **SC-003**: Per-video analysis state on the page updates within 2 seconds of the actual change.
- **SC-004**: 100% of source videos are byte-identical after any sequence of page actions.
- **SC-005**: Selecting an analyzed video shows its content within 1 second.
- **SC-006**: After a failed or stopped job, no partial sidecar or partial film exists, and the page shows the cause.
- **SC-007**: The page cannot be opened from another computer on the same network.

## Assumptions

- The page is a personal local tool for one user; there is no login, because it is available only on the same computer.
- It runs as a small local program started from the command line; a plain static HTML file cannot analyze videos or run ffmpeg.
- Analysis uses the Claude subscription backend by default, as chosen for this project; the other backends stay available only from the `scan` command in v1.
- One folder is managed per run of the page; switching folders means restarting it with another folder.
- Film output goes to a chosen name inside the managed folder's output area unless the user picks another folder-local name.
- Playing the film in the page depends on the browser supporting the film's format.
- Deleting videos or sidecars, editing a plan in the page and running several jobs at once are out of scope for v1.
- Requires the same prerequisites as `scan` and `film` (ffmpeg, Claude Code logged in).

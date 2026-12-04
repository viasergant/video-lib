# VL-15: Ubuntu Dependency Installation Script

**Ticket:** VL-15
**Type:** Task
**Priority:** Medium
**Status:** In Progress

---

## 1. Overview

- **Feature Name:** Ubuntu Automated Dependency Installer (`install.sh`)
- **Problem Statement:** New contributors and deployment engineers cloning the video-lib repo on a fresh Ubuntu machine must manually install Python 3.10+, ffmpeg, Ollama, pull the LLaVA model, create a virtualenv, and install Python packages — a multi-step process that is error-prone, underdocumented, and blocks time-to-first-scan. The README describes prerequisites in prose but provides no executable setup path.
- **Goal:** A single shell script (`install.sh`) at the repo root that, when executed on a supported Ubuntu machine with internet access, brings the system from zero to a state where `scan --folder /path/to/videos` runs successfully — with no manual steps required.
- **Primary Stakeholders:**
  - Developer / contributor (primary user of the script)
  - DevOps / CI pipeline (may call the script in automation)
  - Product Owner (faster onboarding reduces friction)

---

## 2. Epics

## Epic 1: System-Level Dependency Installation
Install all OS-level prerequisites (Python 3.10+, pip, ffmpeg, curl) on Ubuntu via `apt`.

## Epic 2: Ollama + LLaVA Model Setup
Download and install the Ollama daemon, start it, and pull the `llava:latest` model.

## Epic 3: Python Environment Setup
Create a virtualenv, install pinned Python packages from `requirements.txt`, and verify the `scan` CLI entry point is reachable.

## Epic 4: Post-Install Verification
Run a self-check at the end of the script that validates every prerequisite is satisfied and prints a clear success or failure summary.

---

## 3. User Stories

---

### Story 1.1: Install Python 3.10+ and pip via apt

**As a** developer setting up video-lib on a fresh Ubuntu machine,
**I want** the script to install Python 3.10+ and pip using `apt`,
**So that** I do not have to manually identify and install the correct Python version.

**Story Points:** 2 — Straightforward `apt install` with version guard; low complexity.

#### Acceptance Criteria

**Behavioral (Gherkin):**

```gherkin
Scenario: Python is not installed
  Given a fresh Ubuntu machine with no Python installation
  When the user runs ./install.sh
  Then the script installs python3 (>= 3.10) and python3-pip via apt
  And the script prints "Python <version> installed" to stdout

Scenario: Python >= 3.10 is already installed
  Given python3 --version reports 3.10 or higher
  When the user runs ./install.sh
  Then the script skips the python3 apt install step
  And prints "Python <version> already satisfies requirement, skipping"

Scenario: Python < 3.10 is installed
  Given python3 --version reports 3.9 or lower
  When the user runs ./install.sh
  Then the script prints an error: "Installed Python <version> is below minimum 3.10"
  And the script exits with a non-zero exit code
```

**Non-Functional:**
- [ ] Script must run `apt-get update` before any `apt-get install` call to avoid stale package index errors.
- [ ] All `apt-get install` calls must use `-y` flag for non-interactive execution.

#### Edge Cases
- `apt-get update` fails due to a broken PPA or offline mirror — script must print the apt error, inform the user to fix their apt sources, and exit non-zero.
- `python3.10` is installed but `python3` symlink points to `python3.9` — script must handle symlink resolution correctly and still validate version via `python3 --version`.
- Script is run without `sudo` / root — `apt` will fail; script must detect missing privileges early and print: `"This script requires sudo privileges. Re-run with: sudo ./install.sh"` then exit non-zero.

#### Dependencies
- None (first step)

---

### Story 1.2: Install ffmpeg via apt

**As a** developer,
**I want** the script to install `ffmpeg`,
**So that** video probing and audio extraction work without any manual setup.

**Story Points:** 1 — Single `apt install ffmpeg` with presence check.

#### Acceptance Criteria

**Behavioral (Gherkin):**

```gherkin
Scenario: ffmpeg is not installed
  Given ffmpeg is not present on PATH
  When the user runs ./install.sh
  Then the script installs ffmpeg via apt
  And ffmpeg -version exits with code 0 after installation

Scenario: ffmpeg is already installed
  Given ffmpeg is present on PATH
  When the user runs ./install.sh
  Then the script skips the ffmpeg install step
  And prints "ffmpeg already installed, skipping"
```

**Non-Functional:**
- [ ] The installed ffmpeg binary must support PCM/AAC audio codec (standard Ubuntu apt package satisfies this — [ASSUMPTION]).

#### Edge Cases
- `apt` cannot find `ffmpeg` (e.g., on minimal Ubuntu server images missing `universe` repo) — script must attempt to enable the `universe` repository and retry once before failing with a clear error.

#### Dependencies
- Story 1.1 (apt-get update must have already run)

---

### Story 2.1: Install Ollama daemon

**As a** developer,
**I want** the script to download and install Ollama,
**So that** the LLaVA model can be served locally without manually following Ollama's install docs.

**Story Points:** 3 — Involves downloading from an external URL; requires service start and health check.

#### Acceptance Criteria

**Behavioral (Gherkin):**

```gherkin
Scenario: Ollama is not installed
  Given the ollama binary is not on PATH
  When the user runs ./install.sh
  Then the script downloads Ollama via the official install script (https://ollama.ai/install.sh)
  And the ollama binary is available on PATH after installation
  And the script starts the Ollama daemon
  And the Ollama HTTP API at http://localhost:11434 responds within 30 seconds

Scenario: Ollama is already installed
  Given the ollama binary is on PATH
  When the user runs ./install.sh
  Then the script skips the Ollama download step
  And prints "Ollama already installed, skipping download"
  And still ensures the Ollama daemon is running
```

**Non-Functional:**
- [ ] Download must use `curl` (installed in Story 1.2 if absent) or `wget` as fallback — [ASSUMPTION: curl is preferred].
- [ ] Script must wait up to 30 seconds for Ollama to become healthy (polling `http://localhost:11434`) before proceeding; fail with a clear error if it does not respond in time.
- [ ] [TBD] Whether to configure Ollama as a systemd service or simply run it in the background (`ollama serve &`) — see Open Question #3.

#### Edge Cases
- Ollama install script download fails (no internet or DNS failure) — script must exit non-zero with message: `"Failed to download Ollama installer. Check your internet connection."`.
- Ollama daemon starts but immediately crashes (e.g., GPU driver issue on headless server) — the 30-second health poll will fail; script must print the daemon logs if available.
- Ollama is installed but an older incompatible version is present — script must check the Ollama version and warn if it is below `[TBD minimum version]` (see Open Question #4).

#### Dependencies
- Story 1.1 (curl/wget may need to be installed)

---

### Story 2.2: Pull llava:latest model

**As a** developer,
**I want** the script to pull the `llava:latest` model from Ollama,
**So that** the scanner can run LLaVA inference without a separate manual `ollama pull` command.

**Story Points:** 2 — Simple CLI call; main risk is network latency and large download size.

#### Acceptance Criteria

**Behavioral (Gherkin):**

```gherkin
Scenario: llava:latest is not yet pulled
  Given Ollama is running and llava:latest is not in `ollama list`
  When the user runs ./install.sh
  Then the script runs `ollama pull llava:latest`
  And waits for the pull to complete
  And `ollama list` shows llava:latest after completion

Scenario: llava:latest is already present
  Given `ollama list` shows llava:latest
  When the user runs ./install.sh
  Then the script skips the pull step
  And prints "llava:latest already present, skipping pull"
```

**Non-Functional:**
- [ ] The `ollama pull` command must complete without a hard timeout enforced by the script — model download can take several minutes on slow connections. Script must print a progress note: `"Pulling llava:latest — this may take several minutes..."`.
- [ ] [TBD] Whether to support pulling an alternate model tag if a `--model` flag is passed to `install.sh` — see Open Question #5.

#### Edge Cases
- `ollama pull` fails mid-download due to network interruption — Ollama's pull is resumable; the script should not suppress the error and must exit non-zero so the user knows to re-run.
- Disk space is insufficient for the model (~4 GB for `llava:latest`) — `ollama pull` will fail; script should pre-check available disk space and warn if less than 5 GB free before initiating the pull.

#### Dependencies
- Story 2.1 (Ollama daemon must be running)

---

### Story 3.1: Create Python virtualenv

**As a** developer,
**I want** the script to create a `.venv` virtualenv in the repo root,
**So that** Python dependencies are isolated from system packages.

**Story Points:** 1 — Single `python3 -m venv .venv` call with existence check.

#### Acceptance Criteria

**Behavioral (Gherkin):**

```gherkin
Scenario: No virtualenv exists
  Given no .venv directory exists in the repo root
  When the user runs ./install.sh
  Then the script creates .venv using `python3 -m venv .venv`
  And the .venv/bin/activate file is present after creation

Scenario: Virtualenv already exists
  Given .venv directory already exists in the repo root
  When the user runs ./install.sh
  Then the script skips venv creation
  And prints ".venv already exists, skipping creation"
```

**Non-Functional:**
- [ ] Script must NOT activate the virtualenv in the shell environment (sourcing inside a subshell has no effect on the calling shell); instead it must call pip via `.venv/bin/pip` directly.

#### Edge Cases
- `python3 -m venv` fails because `python3-venv` package is not installed (common on minimal Ubuntu) — script must detect the `ensurepip` error and install `python3-venv` via apt before retrying.

#### Dependencies
- Story 1.1 (Python 3.10+ must be installed)

---

### Story 3.2: Install Python packages

**As a** developer,
**I want** the script to install all Python packages from `requirements.txt`,
**So that** all scanner dependencies are available without running pip manually.

**Story Points:** 2 — Straightforward pip install; edge cases around build failures on headless Ubuntu.

#### Acceptance Criteria

**Behavioral (Gherkin):**

```gherkin
Scenario: Fresh virtualenv, packages not yet installed
  Given .venv exists and no packages are installed
  When the user runs ./install.sh
  Then the script runs `.venv/bin/pip install -r requirements.txt`
  And all packages listed in requirements.txt are importable from .venv

Scenario: Packages already installed
  Given all packages in requirements.txt are already installed in .venv
  When the user runs ./install.sh
  Then the script still runs pip install (pip will skip already-installed packages)
  And the command exits with code 0
```

**Non-Functional:**
- [ ] pip must be upgraded to the latest version before installing packages: `.venv/bin/pip install --upgrade pip`.
- [ ] Script must stream pip output to stdout so the user can monitor progress; do not suppress with `-q`.
- [ ] If pip install fails, the script must exit non-zero immediately without proceeding to verification.

#### Edge Cases
- `opencv-python-headless` or `ctranslate2` fails to build/install because system-level libs (e.g., `libgl1`) are missing — script must pre-install known build dependencies via apt: `libgl1 libglib2.0-0` [ASSUMPTION: these are the commonly missing libs on Ubuntu Server].
- `onnxruntime` or `ctranslate2` wheels are unavailable for the detected CPU architecture (e.g., ARM) — pip install will fail; script must detect architecture with `uname -m` and print a clear warning if the arch is not `x86_64`.

#### Dependencies
- Story 3.1 (virtualenv must exist)
- Story 1.1 (Python and pip)

---

### Story 4.1: Post-install self-verification

**As a** developer,
**I want** the script to run a self-check after installation,
**So that** I immediately know whether the environment is correctly set up without having to test it manually.

**Story Points:** 3 — Must check each dependency independently, aggregate results, and produce a human-readable summary.

#### Acceptance Criteria

**Behavioral (Gherkin):**

```gherkin
Scenario: All dependencies installed correctly
  Given install.sh has completed all installation steps
  When the verification phase runs
  Then the script checks: python3 version >= 3.10, ffmpeg on PATH, ollama on PATH, ollama daemon responds at http://localhost:11434, llava:latest present in ollama list, scan CLI importable from .venv
  And prints a summary: "All checks passed. Run: source .venv/bin/activate && scan --folder /path/to/videos"
  And exits with code 0

Scenario: One or more checks fail
  Given at least one dependency is missing or misconfigured after installation
  When the verification phase runs
  Then the script prints each failing check with a [FAIL] prefix and a remediation hint
  And prints a summary: "Installation incomplete. See failures above."
  And exits with a non-zero exit code
```

**Non-Functional:**
- [ ] Each individual check must be labeled clearly: `[OK]` for pass, `[FAIL]` for failure.
- [ ] Total script runtime from start to finish (excluding model pull time) must be under 5 minutes on a machine with a working internet connection and apt cache [ASSUMPTION: standard Ubuntu 22.04 LTS on x86_64].
- [ ] Script must be idempotent — running it twice on a fully set-up machine must produce no errors and exit 0.

#### Edge Cases
- Ollama daemon was started by the script in the background but is killed by the OS (OOM killer) between install and verification — verification will report the Ollama check as failed; the error message must include `"Try running 'ollama serve' manually and check system resources"`.
- `.venv/bin/scan` is not found because `pip install .` was not run (only `requirements.txt` was used) — [ASSUMPTION: the script installs from `requirements.txt`, not `pip install .`; `scan` CLI is therefore invoked as `python scan.py`, not via the registered entry point — see Open Question #6].

#### Dependencies
- Stories 1.1, 1.2, 2.1, 2.2, 3.1, 3.2

---

## 4. Out-of-Scope

- **macOS and Windows support:** This script targets Ubuntu only. macOS instructions exist in the README (`brew install ffmpeg`).
- **Docker / container-based setup:** Containerisation is a separate workstream and is not part of this ticket.
- **GPU / CUDA driver installation:** Ollama will run in CPU mode by default. Installing NVIDIA drivers or CUDA is explicitly excluded.
- **Ansible, Chef, or other configuration management tooling:** Plain bash script only.
- **Upgrading an existing Ollama installation** to a newer version.
- **Uninstall / teardown script:** Not in scope for this ticket.
- **CI/CD integration testing** of the install script itself.
- **Non-LTS Ubuntu versions** (e.g., 23.10): Only LTS releases are targeted — [ASSUMPTION: Ubuntu 22.04 LTS is the primary target; see Open Question #1].
- **Installing dev dependencies** (`.[dev]` extras such as pytest, black, mypy): The script targets run-only mode.
- **Whisper model pre-download:** faster-whisper downloads its model on first `scan` run; pre-fetching is not in scope.

---

## 5. Assumptions

- **[ASSUMPTION]** The primary target Ubuntu version is 22.04 LTS (Jammy). Ubuntu 20.04 LTS may be supported as a secondary target but is not the baseline for AC verification.
- **[ASSUMPTION]** The machine is x86_64 architecture. ARM (e.g., AWS Graviton, Raspberry Pi) is not a supported target for this script.
- **[ASSUMPTION]** The script is run as a user with passwordless `sudo` or directly as root. Interactive sudo prompts mid-script are acceptable.
- **[ASSUMPTION]** The script installs Python packages from `requirements.txt` (pinned lockfile) rather than `pip install .` from `pyproject.toml`, to ensure reproducible installs.
- **[ASSUMPTION]** Ollama is started as a background process (`ollama serve &`) rather than as a systemd service. Systemd service setup is TBD pending Open Question #3.
- **[ASSUMPTION]** `curl` is used to download the Ollama installer (falls back to `wget` if curl is not present).
- **[ASSUMPTION]** The standard Ubuntu `apt` package `ffmpeg` includes PCM/AAC codec support sufficient for faster-whisper audio extraction.
- **[ASSUMPTION]** Missing system libs for OpenCV on Ubuntu Server are limited to `libgl1` and `libglib2.0-0`; this list may need to expand based on testing.
- **[ASSUMPTION]** The `scan` entry point for the purpose of the verification check is `python scan.py` (invoked from repo root) rather than the `scan` console script, since the script installs via `requirements.txt` and not `pip install .`.

---

## 6. Open Questions

| # | Question | Stakeholder | Impact if Unresolved |
|---|----------|-------------|----------------------|
| 1 | Which Ubuntu LTS versions must be supported? 22.04 only, or also 20.04? | Product Owner / DevOps | Affects Python version install path — Ubuntu 20.04 ships Python 3.8 by default, requiring `deadsnakes` PPA for 3.10. |
| 2 | Should the script require passwordless `sudo`, or can it prompt for a sudo password interactively? | Product Owner / Developer | If run in a CI/CD pipeline, interactive sudo prompts will hang the build. |
| 3 | Should Ollama be configured as a systemd service (persistent across reboots) or only started as a background process for the current session? | DevOps / Product Owner | Systemd requires additional service file scaffolding; background process will not survive reboots. |
| 4 | What is the minimum supported Ollama version? | Developer | Without a version gate, the script may silently work against an incompatible Ollama release. |
| 5 | Should `install.sh` accept a `--model` flag to pull a different Ollama model tag (e.g., `llava:13b`)? | Developer | If not, users with non-default models must re-pull manually after install. |
| 6 | Should the script also run `pip install -e .` (or `pip install .`) to register the `scan` console script, or is `python scan.py` sufficient for users? | Developer / Product Owner | Affects whether `scan` is available on PATH after install or if users must cd to the repo root. |
| 7 | Should the script update `README.md` Installation section to reference `install.sh`, or is that a separate ticket? | Product Owner | If yes, this adds scope to the current ticket; should be split if so. |
| 8 | Are there any corporate proxy or firewall constraints that the script must accommodate (e.g., `https_proxy` env variable support)? | DevOps | Without proxy support, `ollama pull` and `pip install` will silently fail in restricted network environments. |

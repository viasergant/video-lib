from __future__ import annotations

SUPPORTED_EXTENSIONS: tuple[str, ...] = (
    ".mp4",
    ".avi",
    ".mkv",
    ".mov",
    ".wmv",
    ".flv",
    ".webm",
    ".m4v",
    ".mpg",
    ".mpeg",
)

DEFAULT_OLLAMA_MODEL: str = "llama3.2-vision:11b"
DEFAULT_OLLAMA_HOST: str = "http://localhost:11434"
DEFAULT_GOOGLE_MODEL: str = "gemini-1.5-flash"

SCENE_THRESHOLD: float = 0.35
MAX_FRAMES_PER_SCENE: int = 1
FRAME_SAMPLE_INTERVAL: float = 2.0

WHISPER_MODEL: str = "base"
WHISPER_DEVICE: str = "cpu"
WHISPER_COMPUTE_TYPE: str = "int8"

DEFAULT_CLAUDE_MODEL: str = "sonnet"
CLAUDE_FRAMES_PER_REQUEST: int = 5
CLAUDE_MAX_FRAMES_PER_VIDEO: int = 20
CLAUDE_REQUEST_TIMEOUT_S: float = 120.0
CLAUDE_PREFLIGHT_TIMEOUT_S: float = 5.0

# --- film command -----------------------------------------------------------
FILM_DEFAULT_TARGET_SECONDS: float = 60.0
FILM_DEFAULT_MAX_PARTS: int = 12
FILM_MAX_PARTS_LIMIT: int = 100
FILM_MAX_SCENARIO_CHARS: int = 4000
FILM_CONTEXT_MAX_CHARS: int = 60_000
FILM_PLANNING_TIMEOUT_S: float = 180.0
FILM_RENDER_TIMEOUT_S: float = 3600.0
FILM_FPS: int = 30
FILM_CANVAS_LANDSCAPE: tuple[int, int] = (1920, 1080)
FILM_CANVAS_PORTRAIT: tuple[int, int] = (1080, 1920)
FILM_PART_END_CLAMP_S: float = 0.25
FILM_DURATION_TOLERANCE_S: float = 0.5
FILM_LENGTH_TOLERANCE: float = 0.10
FILM_SUMMARY_CHARS: int = 400
FILM_FRAME_LINE_CHARS: int = 140
FILM_SPEECH_LINE_CHARS: int = 120
FILM_TRIMMED_LINES_PER_VIDEO: int = 6

# --- web control page -------------------------------------------------------
WEB_DEFAULT_PORT: int = 8765
WEB_MIN_PORT: int = 1024
WEB_MAX_PORT: int = 65535
WEB_MAX_BODY_BYTES: int = 64 * 1024
WEB_RAW_SIDECAR_MAX_BYTES: int = 2 * 1024 * 1024
WEB_FILM_NAME_MAX_CHARS: int = 100
WEB_POLL_SECONDS: float = 1.0
WEB_CANCEL_GRACE_S: float = 10.0

CLIP_DURATION_TOLERANCE_S: float = 0.2
CLIP_STEM_MAX_CHARS: int = 60
CLIP_FOLDER_MAX_CHARS: int = 300
CLIP_CUT_TIMEOUT_S: float = 600.0
CLIP_LIST_NAME: str = "clips.txt"

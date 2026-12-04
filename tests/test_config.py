from scanner.config import (
    DEFAULT_GOOGLE_MODEL,
    DEFAULT_OLLAMA_HOST,
    DEFAULT_OLLAMA_MODEL,
    FRAME_SAMPLE_INTERVAL,
    MAX_FRAMES_PER_SCENE,
    SCENE_THRESHOLD,
    SUPPORTED_EXTENSIONS,
    WHISPER_COMPUTE_TYPE,
    WHISPER_DEVICE,
    WHISPER_MODEL,
)


def test_supported_extensions_are_lowercase_dotted():
    for ext in SUPPORTED_EXTENSIONS:
        assert ext.startswith("."), f"{ext!r} must start with '.'"
        assert ext == ext.lower(), f"{ext!r} must be lowercase"


def test_supported_extensions_includes_common_formats():
    for fmt in (".mp4", ".avi", ".mkv", ".mov"):
        assert fmt in SUPPORTED_EXTENSIONS, f"{fmt} should be in SUPPORTED_EXTENSIONS"


def test_supported_extensions_no_duplicates():
    assert len(SUPPORTED_EXTENSIONS) == len(set(SUPPORTED_EXTENSIONS))


def test_default_ollama_model():
    assert DEFAULT_OLLAMA_MODEL == "llama3.2-vision:11b"


def test_default_ollama_host():
    assert DEFAULT_OLLAMA_HOST.startswith("http")


def test_default_google_model():
    assert DEFAULT_GOOGLE_MODEL
    assert isinstance(DEFAULT_GOOGLE_MODEL, str)


def test_scene_threshold():
    assert SCENE_THRESHOLD == 0.35
    assert 0.0 < SCENE_THRESHOLD < 1.0


def test_max_frames_per_scene():
    assert MAX_FRAMES_PER_SCENE == 1
    assert isinstance(MAX_FRAMES_PER_SCENE, int)


def test_frame_sample_interval():
    assert FRAME_SAMPLE_INTERVAL == 2.0
    assert isinstance(FRAME_SAMPLE_INTERVAL, float)


def test_whisper_model():
    assert WHISPER_MODEL == "base"


def test_whisper_device():
    assert WHISPER_DEVICE == "cpu"


def test_whisper_compute_type():
    assert WHISPER_COMPUTE_TYPE == "int8"


def test_claude_defaults():
    from scanner.config import (
        CLAUDE_FRAMES_PER_REQUEST,
        CLAUDE_MAX_FRAMES_PER_VIDEO,
        CLAUDE_PREFLIGHT_TIMEOUT_S,
        CLAUDE_REQUEST_TIMEOUT_S,
        DEFAULT_CLAUDE_MODEL,
    )

    assert DEFAULT_CLAUDE_MODEL == "sonnet"
    assert CLAUDE_FRAMES_PER_REQUEST == 5
    assert CLAUDE_MAX_FRAMES_PER_VIDEO == 20
    assert CLAUDE_REQUEST_TIMEOUT_S == 120.0
    assert CLAUDE_PREFLIGHT_TIMEOUT_S == 5.0


def test_claude_defaults_meet_request_budget():
    """20 frames at the default batch size plus one overall request is at most 5 requests."""
    from scanner.config import CLAUDE_FRAMES_PER_REQUEST, CLAUDE_MAX_FRAMES_PER_VIDEO

    batches = -(-CLAUDE_MAX_FRAMES_PER_VIDEO // CLAUDE_FRAMES_PER_REQUEST)
    assert batches + 1 <= 5


def test_film_defaults_are_documented_values():
    from scanner import config

    assert config.FILM_DEFAULT_TARGET_SECONDS == 60.0
    assert config.FILM_DEFAULT_MAX_PARTS == 12
    assert config.FILM_CONTEXT_MAX_CHARS == 60_000
    assert config.FILM_PLANNING_TIMEOUT_S == 180.0
    assert config.FILM_RENDER_TIMEOUT_S == 3600.0
    assert config.FILM_FPS == 30
    assert config.FILM_CANVAS_LANDSCAPE == (1920, 1080)
    assert config.FILM_CANVAS_PORTRAIT == (1080, 1920)
    assert config.FILM_PART_END_CLAMP_S == 0.25
    assert config.FILM_DURATION_TOLERANCE_S == 0.5
    assert config.FILM_LENGTH_TOLERANCE == 0.10
    assert (config.FILM_SUMMARY_CHARS, config.FILM_FRAME_LINE_CHARS) == (400, 140)
    assert (config.FILM_SPEECH_LINE_CHARS, config.FILM_TRIMMED_LINES_PER_VIDEO) == (
        120,
        6,
    )


def test_film_default_part_limit_within_hard_limit():
    from scanner import config

    assert 1 <= config.FILM_DEFAULT_MAX_PARTS <= config.FILM_MAX_PARTS_LIMIT

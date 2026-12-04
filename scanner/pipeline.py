from __future__ import annotations

import datetime
import logging
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from scanner.analysis.scene import detect_scene_changes
from scanner.analysis.speech import transcribe_speech
from scanner.analysis.vision import BatchVisionAnalyzer, VisionAnalyzer
from scanner.errors import VisionBackendError
from scanner.models import Event, VideoAnalysis
from scanner.output.sidecar import write_sidecar
from scanner.utils.sampling import subsample_evenly
from scanner.utils.time_format import format_time
from scanner.video.frames import extract_frames, frames_to_base64_jpeg
from scanner.video.probe import probe_video

if TYPE_CHECKING:
    from faster_whisper import WhisperModel

logger = logging.getLogger(__name__)

_MIN_SCENE_CHANGES: int = 3
_GRID_INTERVAL_S: float = 2.0
_MAX_GRID_FRAMES: int = 30


class VideoProcessor:
    """Orchestrates all pipeline stages to analyze a single video file.

    Args:
        analyzer: A :class:`~scanner.analysis.vision.VisionAnalyzer` instance
            (either :class:`~scanner.analysis.vision.LLaVAAnalyzer` for Ollama
            or :class:`~scanner.analysis.vision.GeminiAnalyzer` for Google).
        whisper_model: Pre-loaded ``WhisperModel`` instance (shared across videos).
        model: Model identifier stored in the output :class:`~scanner.models.VideoAnalysis`.
        prompt: Prompt passed to the vision model for each frame and overall.
        max_vision_frames: Optional cap on frames sent to the vision backend per
            video (evenly subsampled); ``None`` means no cap.
    """

    def __init__(
        self,
        analyzer: VisionAnalyzer,
        whisper_model: "WhisperModel",
        model: str,
        prompt: str,
        max_vision_frames: int | None = None,
    ) -> None:
        self._max_vision_frames = max_vision_frames
        self._analyzer = analyzer
        self._whisper_model = whisper_model
        self._model = model
        self._prompt = prompt

    def process(self, video_path: str | Path) -> VideoAnalysis:
        """Run the full analysis pipeline for *video_path*.

        Each stage after ``probe_video`` catches its own exceptions so that
        partial results are still written to the sidecar on failure.

        Args:
            video_path: Path to the video file to analyze.

        Returns:
            A :class:`~scanner.models.VideoAnalysis` with the analysis results.

        Raises:
            RuntimeError: if ``probe_video`` fails — caller should skip the file.
        """
        video_path = Path(video_path)

        # Stage 1: probe — failure skips video entirely (exception propagates)
        logger.info("[1/7] Probing video: %s", video_path.name)
        meta = probe_video(video_path)
        logger.info(
            "      duration=%.1fs, fps=%.2f, resolution=%dx%d, codec=%s",
            meta.duration, meta.fps, meta.width, meta.height, meta.codec,
        )

        # Stage 2: scene detection (already catches internally; returns [] on error)
        logger.info("[2/7] Detecting scene changes ...")
        scene_timestamps = detect_scene_changes(video_path, meta.fps)
        logger.info("      %d scene change(s) detected", len(scene_timestamps))

        # Stage 3: speech transcription (already catches internally; returns [], [] on error)
        logger.info("[3/7] Transcribing speech ...")
        transcript, speech_events = transcribe_speech(video_path, self._whisper_model)
        logger.info("      %d speech segment(s) transcribed", len(transcript))

        # Stage 4: build frame timestamps
        frame_timestamps = _build_frame_timestamps(scene_timestamps, meta.duration)
        if self._max_vision_frames is not None:
            frame_timestamps = subsample_evenly(frame_timestamps, self._max_vision_frames)
        logger.info("[4/7] Frame analysis: %d frame(s) queued for vision inference", len(frame_timestamps))

        # Stage 5: extract frames and describe them
        total_frames = len(frame_timestamps)
        logger.info("[5/7] Running per-frame vision inference ...")
        frames_b64: list[str] = []
        frame_timestamps_ok: list[float] = []
        frame_events: list[Event] = []
        batch_analyzer = self._analyzer if isinstance(self._analyzer, BatchVisionAnalyzer) else None
        frame_idx = 0
        try:
            for ts, frame in extract_frames(video_path, frame_timestamps):
                try:
                    b64 = frames_to_base64_jpeg(frame)
                except RuntimeError:
                    logger.warning("JPEG encoding failed at %.3fs in %s", ts, video_path)
                    frame_idx += 1
                    continue
                frames_b64.append(b64)
                frame_timestamps_ok.append(ts)
                frame_idx += 1
                if batch_analyzer is not None:
                    continue
                logger.info(
                    "      LLM [frame %d/%d at %s] querying model ...",
                    frame_idx, total_frames, format_time(ts),
                )
                description = self._analyzer.describe_frame(b64, self._prompt)
                logger.debug(
                    "      LLM [frame %d/%d at %s] → %s",
                    frame_idx, total_frames, format_time(ts), description,
                )
                frame_events.append(_frame_event(ts, description))
        except VisionBackendError:
            raise
        except Exception:
            logger.warning("Frame extraction failed for %s", video_path, exc_info=True)

        if batch_analyzer is not None and frames_b64:
            logger.info(
                "      LLM [%d frame(s)] querying model in batches ...", len(frames_b64)
            )
            descriptions = batch_analyzer.describe_frames(frames_b64, self._prompt)
            for ts, description in zip(frame_timestamps_ok, descriptions):
                logger.debug("      LLM [frame at %s] → %s", format_time(ts), description)
                frame_events.append(_frame_event(ts, description))

        # Stage 6: overall video description (uses up to 5 frames internally)
        logger.info("[6/7] Generating overall video description from %d frame(s) ...", len(frames_b64))
        overall_description = self._analyzer.describe_video_overall(frames_b64, self._prompt)
        logger.debug("      LLM [overall] → %s", overall_description)

        # Stage 7: build scene-change events from detected timestamps
        scene_events = [
            Event(
                timestamp_seconds=ts,
                timestamp_formatted=format_time(ts),
                type="scene_change",
                description="Scene change detected",
            )
            for ts in scene_timestamps
        ]

        # Stage 8: assemble VideoAnalysis — events sorted by timestamp
        all_events = sorted(
            scene_events + speech_events + frame_events,
            key=lambda e: e.timestamp_seconds,
        )
        analysis = VideoAnalysis(
            file=str(video_path),
            duration_seconds=meta.duration,
            analyzed_at=datetime.datetime.now(datetime.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            model=self._model,
            description=overall_description,
            events=all_events,
            transcript=transcript,
        )

        # Stage 9: write sidecar atomically
        logger.info("[7/7] Writing sidecar (%d event(s)) ...", len(all_events))
        write_sidecar(video_path, analysis)
        logger.info("Analysis complete for %s", video_path.name)
        return analysis


def _frame_event(timestamp: float, description: str) -> Event:
    return Event(
        timestamp_seconds=timestamp,
        timestamp_formatted=format_time(timestamp),
        type="custom",
        description=description,
    )


def _build_frame_timestamps(scene_timestamps: list[float], duration: float) -> list[float]:
    """Return the frame timestamps to extract for scene analysis.

    Uses *scene_timestamps* when 3 or more scene changes are detected.
    Falls back to a uniform grid at :data:`_GRID_INTERVAL_S`-second intervals
    (capped at :data:`_MAX_GRID_FRAMES` frames) when fewer are available.

    Args:
        scene_timestamps: Detected scene-change timestamps in seconds.
        duration: Total video duration in seconds.

    Returns:
        Sorted list of timestamps in seconds.
    """
    if len(scene_timestamps) >= _MIN_SCENE_CHANGES:
        return sorted(scene_timestamps)

    if duration <= 0:
        return []

    n_frames = min(_MAX_GRID_FRAMES, max(1, int(duration / _GRID_INTERVAL_S)))
    return [float(t) for t in np.linspace(0, duration, n_frames, endpoint=False)]

from __future__ import annotations

import json
import logging
import subprocess
from unittest.mock import MagicMock, patch

import pytest

from scanner.video.probe import probe_video
from scanner.models import VideoMeta

FFPROBE_OUTPUT = {
    "streams": [
        {
            "codec_type": "video",
            "codec_name": "h264",
            "width": 1920,
            "height": 1080,
            "r_frame_rate": "30/1",
        }
    ],
    "format": {
        "duration": "125.5",
    },
}

_PATCH = "scanner.video.probe.subprocess.run"


def _mock_run(output: dict):
    mock = MagicMock()
    mock.stdout = json.dumps(output)
    return mock


class TestProbeVideo:
    def test_returns_video_meta(self):
        with patch(_PATCH, return_value=_mock_run(FFPROBE_OUTPUT)):
            meta = probe_video("video.mp4")

        assert isinstance(meta, VideoMeta)
        assert meta.path == "video.mp4"
        assert meta.duration == 125.5
        assert meta.fps == 30.0
        assert meta.width == 1920
        assert meta.height == 1080
        assert meta.codec == "h264"

    def test_path_converted_to_str(self, tmp_path):
        fake = tmp_path / "clip.mp4"
        with patch(_PATCH, return_value=_mock_run(FFPROBE_OUTPUT)):
            meta = probe_video(fake)

        assert meta.path == str(fake)

    def test_fractional_fps(self):
        output = {
            **FFPROBE_OUTPUT,
            "streams": [{**FFPROBE_OUTPUT["streams"][0], "r_frame_rate": "30000/1001"}],
        }
        with patch(_PATCH, return_value=_mock_run(output)):
            meta = probe_video("video.mp4")

        assert abs(meta.fps - 29.97) < 0.01

    def test_duration_falls_back_to_stream(self):
        output = {
            "streams": [{**FFPROBE_OUTPUT["streams"][0], "duration": "60.0"}],
            "format": {},
        }
        with patch(_PATCH, return_value=_mock_run(output)):
            meta = probe_video("video.mp4")

        assert meta.duration == 60.0

    def test_raises_when_duration_missing_from_both_sources(self):
        output = {"streams": [FFPROBE_OUTPUT["streams"][0]], "format": {}}
        with patch(_PATCH, return_value=_mock_run(output)):
            with pytest.raises(RuntimeError, match="Failed to parse"):
                probe_video("video.mp4")

    def test_raises_on_ffprobe_error(self):
        with patch(_PATCH, side_effect=subprocess.CalledProcessError(1, "ffprobe")):
            with pytest.raises(RuntimeError, match="ffprobe failed"):
                probe_video("bad.mp4")

    def test_raises_when_ffprobe_not_found(self):
        with patch(_PATCH, side_effect=FileNotFoundError):
            with pytest.raises(RuntimeError, match="ffprobe failed"):
                probe_video("video.mp4")

    def test_raises_on_timeout(self):
        with patch(_PATCH, side_effect=subprocess.TimeoutExpired("ffprobe", 30)):
            with pytest.raises(RuntimeError, match="ffprobe failed"):
                probe_video("video.mp4")

    def test_raises_on_missing_video_stream(self):
        output = {"streams": [], "format": {"duration": "10.0"}}
        with patch(_PATCH, return_value=_mock_run(output)):
            with pytest.raises(RuntimeError, match="Failed to parse"):
                probe_video("video.mp4")

    def test_raises_on_invalid_json(self):
        mock = MagicMock()
        mock.stdout = "not json"
        with patch(_PATCH, return_value=mock):
            with pytest.raises(RuntimeError, match="Failed to parse"):
                probe_video("video.mp4")

    def test_logs_error_on_ffprobe_failure(self, caplog):
        with patch(_PATCH, side_effect=subprocess.CalledProcessError(1, "ffprobe")):
            with caplog.at_level(logging.ERROR, logger="scanner.video.probe"):
                with pytest.raises(RuntimeError):
                    probe_video("bad.mp4")

        assert any("ffprobe failed" in r.message for r in caplog.records)

    def test_logs_error_on_parse_failure(self, caplog):
        output = {"streams": [], "format": {}}
        with patch(_PATCH, return_value=_mock_run(output)):
            with caplog.at_level(logging.ERROR, logger="scanner.video.probe"):
                with pytest.raises(RuntimeError):
                    probe_video("video.mp4")

        assert any("Failed to parse" in r.message for r in caplog.records)


def _render_output(video_extra=None, audio=True, duration="12.5"):
    video = {"codec_type": "video", "codec_name": "hevc", "width": 1920, "height": 1080}
    video.update(video_extra or {})
    streams = [video] + (
        [{"codec_type": "audio", "codec_name": "aac"}] if audio else []
    )
    return {"streams": streams, "format": {"duration": duration}}


def _run_render(data):
    from scanner.video.probe import probe_render_info

    completed = MagicMock(stdout=json.dumps(data))
    with patch(_PATCH, return_value=completed):
        return probe_render_info("/v.mov")


@pytest.mark.parametrize(
    "raw,expected", [(-90, 270), (90, 90), (180, 180), (-180, 180), (0, 0)]
)
def test_render_info_rotation_from_display_matrix(raw, expected):
    data = _render_output(
        {"side_data_list": [{"side_data_type": "Display Matrix", "rotation": raw}]}
    )
    assert _run_render(data).rotation == expected


def test_render_info_rotation_from_tag_and_default():
    assert _run_render(_render_output({"tags": {"rotate": "90"}})).rotation == 90
    assert _run_render(_render_output()).rotation == 0


def test_render_info_rotation_unsupported_raises():
    data = _render_output({"side_data_list": [{"rotation": 45}]})
    with pytest.raises(RuntimeError):
        _run_render(data)


def test_render_info_audio_present_and_absent():
    assert _run_render(_render_output(audio=True)).has_audio is True
    assert _run_render(_render_output(audio=False)).has_audio is False


@pytest.mark.parametrize(
    "transfer,hdr",
    [("smpte2084", True), ("arib-std-b67", True), ("bt709", False), (None, False)],
)
def test_render_info_hdr(transfer, hdr):
    extra = {"color_transfer": transfer} if transfer else {}
    assert _run_render(_render_output(extra)).hdr is hdr


def test_render_info_real_duration_and_size():
    info = _run_render(_render_output(duration="58.2"))
    assert (info.duration_seconds, info.width, info.height) == (58.2, 1920, 1080)


def test_render_info_duration_falls_back_to_stream():
    data = {
        "streams": [
            {"codec_type": "video", "width": 4, "height": 2, "duration": "3.0"}
        ],
        "format": {},
    }
    assert _run_render(data).duration_seconds == 3.0


def test_render_info_no_video_stream_raises():
    data = {"streams": [{"codec_type": "audio"}], "format": {"duration": "1"}}
    with pytest.raises(RuntimeError):
        _run_render(data)


def test_render_info_ffprobe_failure_raises():
    from scanner.video.probe import probe_render_info

    with (
        patch(_PATCH, side_effect=subprocess.CalledProcessError(1, "ffprobe")),
        pytest.raises(RuntimeError),
    ):
        probe_render_info("/v.mov")


def test_render_info_bad_json_raises():
    from scanner.video.probe import probe_render_info

    with (
        patch(_PATCH, return_value=MagicMock(stdout="not json")),
        pytest.raises(RuntimeError),
    ):
        probe_render_info("/v.mov")

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from scanner.film.clips import CLIP_DONE, CLIP_FAILED, ClipExportError, ClipsExistError
from scanner.film.clips_cli import main
from scanner.film.models import EditPlan, Part
from scanner.film.plan_io import write_plan


def make_plan_file(tmp_path: Path) -> Path:
    parts = [
        Part(Path("/src/a.mov"), 0.0, 3.0, "r1"),
        Part(Path("/src/b.mov"), 1.0, 5.0, "r2"),
    ]
    path = tmp_path / "trip.plan.json"
    write_plan(EditPlan("s", 20.0, 12, "T", parts), path)
    return path


def fake_export(fail=(), raises=None):
    def export(
        plan, folder, force=False, on_start=None, on_written=None, on_failure=None, **_
    ):
        from scanner.film.clips import ExportOutcome, plan_clips

        if raises:
            raise raises
        clips = plan_clips(plan)
        for clip in clips:
            on_start(clip, len(clips))
            if clip.number in fail:
                clip.state, clip.error = CLIP_FAILED, "boom"
                on_failure(clip)
            else:
                clip.state = CLIP_DONE
                on_written(clip)
        return ExportOutcome(clips, folder)

    return export


def run(tmp_path, *args, export=None, ffmpeg=True, lacking=()):
    plan = make_plan_file(tmp_path)
    with (
        patch(
            "scanner.film.clips_cli.export_clips", side_effect=export or fake_export()
        ) as exp,
        patch(
            "scanner.film.clips_cli.shutil.which",
            return_value="/bin/x" if ffmpeg else None,
        ),
        patch("scanner.film.clips_cli.missing_encoders", return_value=list(lacking)),
    ):
        result = CliRunner().invoke(main, ["--plan", str(plan), *args])
    return result, exp


def test_plan_and_output_dir_are_required(tmp_path):
    assert CliRunner().invoke(main, []).exit_code == 2
    plan = make_plan_file(tmp_path)
    assert CliRunner().invoke(main, ["--plan", str(plan)]).exit_code == 2
    assert (
        CliRunner()
        .invoke(main, ["--plan", str(tmp_path / "no.json"), "--output-dir", "x"])
        .exit_code
        == 2
    )


def test_progress_and_summary_lines(tmp_path):
    result, _ = run(tmp_path, "--output-dir", str(tmp_path / "out"))
    lines = result.output.splitlines()
    assert lines[:4] == [
        "Clip 1/2: 01_a.mp4",
        "Written: 01_a.mp4",
        "Clip 2/2: 02_b.mp4",
        "Written: 02_b.mp4",
    ]
    assert (
        lines[4]
        == f"Clips: 2 of 2 | Length: 7.0s | Folder: {(tmp_path / 'out').resolve()}"
    )
    assert result.exit_code == 0


def test_the_clip_list_is_announced_when_it_exists(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "clips.txt").write_text("x")
    result, _ = run(tmp_path, "--output-dir", str(out))
    assert f"List: {out.resolve() / 'clips.txt'}" in result.output
    out2 = tmp_path / "out2"
    result, _ = run(tmp_path, "--output-dir", str(out2))
    assert "List:" not in result.output


def test_a_failed_clip_exits_1_and_names_it(tmp_path):
    result, _ = run(
        tmp_path, "--output-dir", str(tmp_path / "out"), export=fake_export(fail=[2])
    )
    assert result.exit_code == 1
    assert "ERROR: Clip 2 (b.mov): boom" in result.output
    assert "Clips: 1 of 2" in result.output


def test_force_is_passed_on(tmp_path):
    result, exp = run(tmp_path, "--output-dir", str(tmp_path / "o"), "--force")
    assert result.exit_code == 0 and exp.call_args.kwargs["force"] is True
    _, exp = run(tmp_path, "--output-dir", str(tmp_path / "o"))
    assert exp.call_args.kwargs["force"] is False


def test_existing_files_are_listed_in_the_refusal(tmp_path):
    result, _ = run(
        tmp_path,
        "--output-dir",
        str(tmp_path / "o"),
        export=fake_export(raises=ClipsExistError(["01_a.mp4", "clips.txt"])),
    )
    assert result.exit_code == 1
    assert "01_a.mp4, clips.txt" in result.output and "--force" in result.output


def test_export_errors_are_clear(tmp_path):
    result, _ = run(
        tmp_path,
        "--output-dir",
        str(tmp_path / "o"),
        export=fake_export(raises=ClipExportError("Cannot create the folder x")),
    )
    assert (
        result.exit_code == 1 and "ERROR: Cannot create the folder x" in result.output
    )


@pytest.mark.parametrize("relation", ["same", "inside", "contains"])
def test_output_dir_related_to_the_source_folder_is_refused_before_any_work(
    tmp_path, relation
):
    source = tmp_path / "videos"
    source.mkdir()
    out = {"same": source, "inside": source / "clips", "contains": tmp_path}[relation]
    result, exp = run(tmp_path, "--output-dir", str(out), "--folder", str(source))
    assert result.exit_code == 1 and "must not be the video folder" in result.output
    exp.assert_not_called()


def test_unrelated_folder_is_accepted(tmp_path):
    source = tmp_path / "videos"
    source.mkdir()
    result, exp = run(
        tmp_path, "--output-dir", str(tmp_path / "clips"), "--folder", str(source)
    )
    assert result.exit_code == 0 and exp.call_count == 1


def test_invalid_plan_is_refused(tmp_path):
    bad = tmp_path / "bad.plan.json"
    bad.write_text(json.dumps({"version": 1, "parts": []}))
    result = CliRunner().invoke(
        main, ["--plan", str(bad), "--output-dir", str(tmp_path / "o")]
    )
    assert result.exit_code == 1 and "plan has no parts" in result.output


def test_missing_ffmpeg_and_encoders_are_refused(tmp_path):
    result, _ = run(tmp_path, "--output-dir", str(tmp_path / "o"), ffmpeg=False)
    assert result.exit_code == 1 and "ffmpeg not found" in result.output
    result, _ = run(tmp_path, "--output-dir", str(tmp_path / "o"), lacking=["libx264"])
    assert result.exit_code == 1 and "libx264" in result.output


def test_interrupt_exits_130(tmp_path):
    result, _ = run(
        tmp_path,
        "--output-dir",
        str(tmp_path / "o"),
        export=fake_export(raises=KeyboardInterrupt()),
    )
    assert result.exit_code == 130 and "Interrupted." in result.output


def test_a_long_list_of_existing_files_is_shortened(tmp_path):
    names = [f"{i:02d}_a.mp4" for i in range(1, 9)] + ["clips.txt"]
    result, _ = run(
        tmp_path,
        "--output-dir",
        str(tmp_path / "o"),
        export=fake_export(raises=ClipsExistError(names)),
    )
    assert (
        "01_a.mp4, 02_a.mp4, 03_a.mp4, 04_a.mp4, 05_a.mp4 and 4 more" in result.output
    )
    assert "06_a.mp4" not in result.output

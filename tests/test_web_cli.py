from __future__ import annotations

from unittest.mock import MagicMock, patch

from click.testing import CliRunner

from scanner.web.cli import main


class FakeServer:
    def __init__(self, interrupt=False):
        self.server_address = ("127.0.0.1", 8123)
        self.interrupt = interrupt
        self.closed = False

    def serve_forever(self):
        if self.interrupt:
            raise KeyboardInterrupt

    def server_close(self):
        self.closed = True


def run(tmp_path, *args, server=None, create_error=None):
    folder = tmp_path / "videos"
    folder.mkdir(exist_ok=True)
    fake = server or FakeServer()
    create = MagicMock(return_value=fake, side_effect=create_error)
    manager_cls = MagicMock()
    with (
        patch("scanner.web.cli.create_server", create),
        patch("scanner.web.cli.JobManager", manager_cls),
        patch("scanner.web.cli.webbrowser.open") as opener,
    ):
        result = CliRunner().invoke(main, ["--folder", str(folder), *args])
    return result, create, manager_cls, opener, fake


def test_folder_must_exist(tmp_path):
    result = CliRunner().invoke(main, ["--folder", str(tmp_path / "missing")])
    assert result.exit_code != 0


def test_startup_output_has_token_url_and_hint(tmp_path):
    result, create, _, opener, _ = run(tmp_path)
    assert result.exit_code == 0
    first, second = result.output.splitlines()[:2]
    assert first.startswith("Video Library page: http://127.0.0.1:8123/?t=")
    assert second == "Press Ctrl-C to stop."
    opener.assert_called_once()
    assert create.call_args.args[1] == 8765  # default port


def test_no_browser_suppresses_opening(tmp_path):
    _, _, _, opener, _ = run(tmp_path, "--no-browser")
    opener.assert_not_called()


def test_default_output_dir_is_next_to_folder(tmp_path):
    _, _, manager_cls, _, _ = run(tmp_path)
    folder, output = manager_cls.call_args.args[:2]
    assert (
        output == tmp_path.resolve() / "videos_films"
        and folder == tmp_path.resolve() / "videos"
    )


def test_output_dir_inside_folder_refused(tmp_path):
    inside = tmp_path / "videos" / "films"
    result, create, *_ = run(tmp_path, "--output-dir", str(inside))
    assert result.exit_code == 1 and "must not be inside" in result.output
    create.assert_not_called()


def test_output_dir_containing_folder_refused(tmp_path):
    result, create, *_ = run(tmp_path, "--output-dir", str(tmp_path))
    assert result.exit_code == 1
    create.assert_not_called()


def test_port_range(tmp_path):
    assert run(tmp_path, "--port", "80")[0].exit_code == 1
    assert run(tmp_path, "--port", "70000")[0].exit_code != 0
    result, create, *_ = run(tmp_path, "--port", "0")
    assert result.exit_code == 0 and create.call_args.args[1] == 0


def test_port_in_use_gives_clear_error(tmp_path):
    result, *_ = run(tmp_path, create_error=OSError("Address already in use"))
    assert result.exit_code == 1 and "Cannot listen on 127.0.0.1" in result.output


def test_ctrl_c_exits_zero_and_shuts_the_manager_down(tmp_path):
    server = FakeServer(interrupt=True)
    result, _, manager_cls, _, _ = run(tmp_path, server=server)
    assert result.exit_code == 0
    manager_cls.return_value.shutdown.assert_called_once()
    assert server.closed


def test_sigint_is_restored_so_children_can_be_cancelled(tmp_path):
    import signal

    with patch("scanner.web.cli.signal.signal") as set_signal:
        run(tmp_path)
    set_signal.assert_called_once_with(signal.SIGINT, signal.default_int_handler)

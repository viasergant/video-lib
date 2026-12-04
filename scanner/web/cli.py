from __future__ import annotations

import logging
import secrets
import signal
import sys
import webbrowser
from pathlib import Path

import click

from scanner.config import WEB_DEFAULT_PORT, WEB_MAX_PORT, WEB_MIN_PORT
from scanner.utils.logging import setup_logging
from scanner.web.jobs import JobManager
from scanner.web.library import DurationCache, VideoEntry, list_videos
from scanner.web.server import AppContext, create_server

logger = logging.getLogger(__name__)


def _fail(message: str) -> None:
    click.echo(f"ERROR: {message}", err=True)
    sys.exit(1)


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


@click.command()
@click.option(
    "--folder",
    required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Folder of source videos to manage.",
)
@click.option(
    "--output-dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Where films and plans are written (default: <folder>_films, next to the folder).",
)
@click.option(
    "--port",
    type=click.IntRange(0, WEB_MAX_PORT),
    default=WEB_DEFAULT_PORT,
    show_default=True,
    help=f"Port on 127.0.0.1 ({WEB_MIN_PORT}-{WEB_MAX_PORT}); 0 picks a free port.",
)
@click.option("--recursive", is_flag=True, default=False, help="Include sub-folders.")
@click.option(
    "--no-browser", is_flag=True, default=False, help="Do not open the browser."
)
@click.option(
    "--verbose", is_flag=True, default=False, help="Enable DEBUG-level logging."
)
def main(
    folder: Path,
    output_dir: Path | None,
    port: int,
    recursive: bool,
    no_browser: bool,
    verbose: bool,
) -> None:
    """Start the local web page that manages scan and film for one folder."""
    setup_logging(verbose=verbose)
    # A server started in the background inherits "ignore SIGINT"; its child commands would
    # inherit it too and could not be cancelled (they rely on SIGINT for their cleanup).
    signal.signal(signal.SIGINT, signal.default_int_handler)
    if port != 0 and port < WEB_MIN_PORT:
        _fail(f"--port must be 0 or between {WEB_MIN_PORT} and {WEB_MAX_PORT}.")

    folder = folder.resolve()
    output = (output_dir or folder.parent / f"{folder.name}_films").resolve()
    if _inside(output, folder) or _inside(folder, output):
        _fail("--output-dir must not be inside the video folder (or contain it).")

    token = secrets.token_urlsafe(24)
    cache = DurationCache()

    def lister() -> list[VideoEntry]:
        return list_videos(folder, recursive, cache=cache)

    manager = JobManager(folder, output, lister, recursive=recursive)
    ctx = AppContext(
        folder=folder,
        output_dir=output,
        token=token,
        manager=manager,
        recursive=recursive,
        cache=cache,
    )

    try:
        server = create_server(ctx, port)
    except OSError as exc:
        _fail(f"Cannot listen on 127.0.0.1:{port}: {exc}")
        return

    url = f"http://127.0.0.1:{server.server_address[1]}/?t={token}"
    click.echo(f"Video Library page: {url}")
    click.echo("Press Ctrl-C to stop.")
    if not no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        manager.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()

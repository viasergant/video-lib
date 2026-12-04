from __future__ import annotations

import hmac
import json
import logging
import re
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import parse_qs, unquote, urlsplit

from scanner.config import WEB_MAX_BODY_BYTES
from scanner.web.jobs import (
    ClipExportRequestData,
    ExistsError,
    FilmRequestData,
    JobBusyError,
    NoJobRunningError,
    NothingToAnalyzeError,
    RequestError,
    is_film_name,
    is_plan_name,
    validate_clip_request,
    validate_film_request,
)
from scanner.web.library import (
    DurationCache,
    VideoEntry,
    list_films,
    list_plans,
    list_videos,
    read_plan_json,
    read_sidecar_view,
)

logger = logging.getLogger(__name__)

_STATIC_DIR = Path(__file__).parent / "static"
_CHUNK_BYTES = 64 * 1024
_RANGE = re.compile(r"bytes=(\d*)-(\d*)$")
_SIDECAR_ROUTE = re.compile(r"/api/videos/([A-Za-z0-9]+)/sidecar$")
_PLAN_ROUTE = re.compile(r"/api/films/([^/]+)/plan$")
_FILM_ROUTE = re.compile(r"/films/([^/]+)$")


class Manager(Protocol):
    """What the server needs from the job manager."""

    def current(self) -> dict[str, Any] | None: ...
    def video_states(self) -> dict[str, tuple[str, str | None]]: ...
    def start_analyze(self, video_id: str | None = None) -> dict[str, Any]: ...
    def start_film(self, request: FilmRequestData) -> dict[str, Any]: ...
    def start_clips(self, request: ClipExportRequestData) -> dict[str, Any]: ...
    def cancel(self) -> dict[str, Any]: ...
    def shutdown(self) -> None: ...


@dataclass
class AppContext:
    """Everything a request handler needs."""

    folder: Path
    output_dir: Path
    token: str
    manager: Manager
    recursive: bool = False
    cache: DurationCache = field(default_factory=DurationCache)
    allowed_hosts: set[str] = field(default_factory=set)

    def list_videos(self) -> list[VideoEntry]:
        return list_videos(self.folder, self.recursive, cache=self.cache)


class _HttpError(Exception):
    def __init__(
        self, status: int, message: str, extra: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.extra = extra or {}


def make_handler(ctx: AppContext) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "VideoLibPage"

        # -- logging: never the query string (it carries the token) ---------
        def log_message(self, format: str, *args: Any) -> None:
            logger.debug("http: %s", (format % args).split("?")[0])

        # -- entry points ---------------------------------------------------
        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

        def _handle(self, method: str) -> None:
            try:
                parsed = urlsplit(self.path)
                path = unquote(parsed.path)
                query = parse_qs(parsed.query)
                self._check_host()
                self._check_token(path, query)
                body: dict[str, Any] = {}
                if method == "POST":
                    self._check_origin()
                    body = self._read_body()
                self._dispatch(method, path, query, body)
            except _HttpError as exc:
                self._send_json(exc.status, {"error": str(exc), **exc.extra})
            except (BrokenPipeError, ConnectionResetError):
                logger.debug("client went away")
            except Exception:
                logger.exception("Unhandled error in request handler")
                self._send_json(500, {"error": "Internal error"})

        # -- security -------------------------------------------------------
        def _check_host(self) -> None:
            if self.headers.get("Host", "") not in ctx.allowed_hosts:
                raise _HttpError(403, "Forbidden host")

        def _check_token(self, path: str, query: dict[str, list[str]]) -> None:
            supplied = self.headers.get("X-Token")
            if supplied is None and (path == "/" or path.startswith("/films/")):
                values = query.get("t")
                supplied = values[0] if values else None
            if supplied is None or not hmac.compare_digest(supplied, ctx.token):
                raise _HttpError(401, "Missing or wrong token")

        def _check_origin(self) -> None:
            origin = self.headers.get("Origin")
            if (
                origin is not None
                and origin.removeprefix("http://") not in ctx.allowed_hosts
            ):
                raise _HttpError(403, "Forbidden origin")

        def _read_body(self) -> dict[str, Any]:
            length_text = self.headers.get("Content-Length", "0") or "0"
            try:
                length = int(length_text)
            except ValueError as exc:
                raise _HttpError(400, "Bad Content-Length") from exc
            if length > WEB_MAX_BODY_BYTES:
                raise _HttpError(413, "Request body too large")
            if length <= 0:
                return {}
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise _HttpError(400, "Body is not valid JSON") from exc
            if not isinstance(data, dict):
                raise _HttpError(400, "Body must be a JSON object")
            return data

        # -- routing --------------------------------------------------------
        def _dispatch(
            self,
            method: str,
            path: str,
            query: dict[str, list[str]],
            body: dict[str, Any],
        ) -> None:
            if method == "GET":
                if path == "/":
                    return self._send_page()
                if path == "/api/videos":
                    return self._videos()
                if path == "/api/job":
                    return self._send_json(200, {"job": ctx.manager.current()})
                if path == "/api/films":
                    return self._send_json(
                        200,
                        {
                            "films": list_films(ctx.output_dir),
                            "plans": list_plans(ctx.output_dir),
                        },
                    )
                match = _SIDECAR_ROUTE.match(path)
                if match:
                    return self._sidecar(match.group(1))
                match = _PLAN_ROUTE.match(path)
                if match:
                    return self._plan(match.group(1))
                match = _FILM_ROUTE.match(path)
                if match:
                    return self._film_file(match.group(1), "download" in query)
            else:
                if path == "/api/analyze":
                    return self._analyze(body)
                if path == "/api/film":
                    return self._film(body)
                if path == "/api/clips":
                    return self._clips(body)
                if path == "/api/job/cancel":
                    return self._cancel()
            raise _HttpError(404, "Not found")

        # -- handlers -------------------------------------------------------
        def _send_page(self) -> None:
            data = (_STATIC_DIR / "index.html").read_bytes()
            self._send_bytes(200, data, "text/html; charset=utf-8")

        def _videos(self) -> None:
            overlay = ctx.manager.video_states()
            videos = []
            for entry in ctx.list_videos():
                state, error = "not_analyzed", None
                if entry.analyzed:
                    state = "analyzed"
                elif entry.id in overlay and overlay[entry.id][0] in (
                    "waiting",
                    "analyzing",
                    "failed",
                ):
                    state, error = overlay[entry.id]
                videos.append(
                    {
                        "id": entry.id,
                        "name": entry.name,
                        "size_bytes": entry.size_bytes,
                        "duration_seconds": entry.duration_seconds,
                        "state": state,
                        "error": error,
                    }
                )
            self._send_json(
                200,
                {
                    "folder": str(ctx.folder),
                    "output_dir": str(ctx.output_dir),
                    "videos": videos,
                },
            )

        def _entry(self, video_id: str) -> VideoEntry:
            for entry in ctx.list_videos():
                if entry.id == video_id:
                    return entry
            raise _HttpError(404, "Unknown video")

        def _sidecar(self, video_id: str) -> None:
            entry = self._entry(video_id)
            try:
                view = read_sidecar_view(entry.path)
            except ValueError as exc:
                raise _HttpError(422, str(exc)) from exc
            if view is None:
                raise _HttpError(404, "Not analyzed")
            self._send_json(200, view)

        def _analyze(self, body: dict[str, Any]) -> None:
            video = body.get("video")
            if video is not None and not isinstance(video, str):
                raise _HttpError(400, "video must be a video id")
            try:
                job = ctx.manager.start_analyze(video)
            except JobBusyError as exc:
                raise _HttpError(409, str(exc), {"job": exc.job}) from exc
            except NothingToAnalyzeError as exc:
                raise _HttpError(400, str(exc)) from exc
            except RequestError as exc:
                raise _HttpError(404, str(exc)) from exc
            self._send_json(202, {"job": job})

        def _film(self, body: dict[str, Any]) -> None:
            try:
                request = validate_film_request(body, ctx.output_dir)
                job = ctx.manager.start_film(request)
            except RequestError as exc:
                raise _HttpError(400, str(exc), {"field": exc.field}) from exc
            except ExistsError as exc:
                raise _HttpError(409, "exists", {"names": exc.names}) from exc
            except JobBusyError as exc:
                raise _HttpError(409, str(exc), {"job": exc.job}) from exc
            self._send_json(202, {"job": job})

        def _clips(self, body: dict[str, Any]) -> None:
            try:
                request = validate_clip_request(body, ctx.output_dir, ctx.folder)
                job = ctx.manager.start_clips(request)
            except RequestError as exc:
                raise _HttpError(400, str(exc), {"field": exc.field}) from exc
            except ExistsError as exc:
                raise _HttpError(409, "exists", {"names": exc.names}) from exc
            except JobBusyError as exc:
                raise _HttpError(409, str(exc), {"job": exc.job}) from exc
            self._send_json(202, {"job": job})

        def _cancel(self) -> None:
            try:
                job = ctx.manager.cancel()
            except NoJobRunningError as exc:
                raise _HttpError(409, str(exc)) from exc
            self._send_json(200, {"job": job})

        def _plan(self, name: str) -> None:
            if not is_plan_name(name):
                raise _HttpError(404, "Not found")
            try:
                plan = read_plan_json(ctx.output_dir, name)
            except ValueError as exc:
                raise _HttpError(422, str(exc)) from exc
            if plan is None:
                raise _HttpError(404, "Not found")
            self._send_json(200, plan)

        def _film_file(self, name: str, download: bool) -> None:
            if not is_film_name(name):
                raise _HttpError(404, "Not found")
            path = ctx.output_dir / name
            if not path.is_file():
                raise _HttpError(404, "Not found")
            size = path.stat().st_size
            start, end, status = 0, size - 1, 200
            range_header = self.headers.get("Range")
            if range_header:
                start, end = self._parse_range(range_header, size)
                status = 206
            headers = {
                "Content-Type": "video/mp4",
                "Accept-Ranges": "bytes",
                "Content-Length": str(end - start + 1),
            }
            if status == 206:
                headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            if download:
                headers["Content-Disposition"] = f'attachment; filename="{name}"'
            self._start(status, headers)
            with path.open("rb") as handle:
                handle.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    chunk = handle.read(min(_CHUNK_BYTES, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        @staticmethod
        def _parse_range(header: str, size: int) -> tuple[int, int]:
            match = _RANGE.match(header.strip())
            if (
                match is None
                or (not match.group(1) and not match.group(2))
                or size == 0
            ):
                raise _HttpError(416, "Bad range")
            first, last = match.groups()
            if first:
                start = int(first)
                end = int(last) if last else size - 1
            else:
                start = max(size - int(last), 0)
                end = size - 1
            end = min(end, size - 1)
            if start > end or start >= size:
                raise _HttpError(416, "Bad range")
            return start, end

        # -- responses ------------------------------------------------------
        def _start(self, status: int, headers: dict[str, str]) -> None:
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                "script-src 'self' 'unsafe-inline'; media-src 'self'",
            )
            self.end_headers()

        def _send_bytes(self, status: int, data: bytes, content_type: str) -> None:
            self._start(
                status, {"Content-Type": content_type, "Content-Length": str(len(data))}
            )
            self.wfile.write(data)

        def _send_json(self, status: int, payload: Any) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, data, "application/json; charset=utf-8")

    return Handler


def create_server(ctx: AppContext, port: int) -> ThreadingHTTPServer:
    """Bind ``127.0.0.1`` only and set the accepted ``Host`` values to the bound port."""
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(ctx))
    server.daemon_threads = True
    bound = server.server_address[1]
    ctx.allowed_hosts = {f"127.0.0.1:{bound}", f"localhost:{bound}"}
    return server

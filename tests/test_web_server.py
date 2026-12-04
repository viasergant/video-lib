from __future__ import annotations

import http.client
import json
import logging
import threading
from pathlib import Path

import pytest

from scanner.models import VideoAnalysis
from scanner.output.sidecar import write_sidecar
from scanner.web.jobs import (
    ExistsError,
    JobBusyError,
    NoJobRunningError,
    NothingToAnalyzeError,
    RequestError,
)
from scanner.web.server import AppContext, create_server

TOKEN = "secret-token"
JOB = {"id": "j1", "kind": "analyze", "state": "running"}


class FakeManager:
    def __init__(self):
        self.calls: list[tuple] = []
        self.job: dict | None = None
        self.states: dict = {}
        self.error: Exception | None = None

    def current(self):
        return self.job

    def video_states(self):
        return self.states

    def _go(self, name, *args):
        self.calls.append((name, *args))
        if self.error:
            raise self.error
        return dict(JOB, kind=name)

    def start_analyze(self, video_id=None):
        return self._go("analyze", video_id)

    def start_film(self, request):
        return self._go("film", request)

    def start_clips(self, request):
        return self._go("clips", request)

    def cancel(self):
        return self._go("cancel")

    def shutdown(self):
        pass


@pytest.fixture
def app(tmp_path):
    folder = tmp_path / "videos"
    folder.mkdir()
    out = tmp_path / "films"
    out.mkdir()
    manager = FakeManager()
    ctx = AppContext(folder=folder, output_dir=out, token=TOKEN, manager=manager)
    server = create_server(ctx, 0)
    thread = threading.Thread(
        target=lambda: server.serve_forever(poll_interval=0.01), daemon=True
    )
    thread.start()
    ctx.port = server.server_address[1]
    ctx.manager_fake = manager
    yield ctx
    server.shutdown()
    server.server_close()


def call(
    app, method, path, body=None, headers=None, token=True, host=None, raw_body=None
):
    conn = http.client.HTTPConnection("127.0.0.1", app.port, timeout=5)
    hdrs = {"Host": host or f"127.0.0.1:{app.port}"}
    if token:
        hdrs["X-Token"] = TOKEN
    hdrs.update(headers or {})
    payload = (
        raw_body
        if raw_body is not None
        else (json.dumps(body).encode() if body is not None else None)
    )
    if payload is not None:
        hdrs["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=hdrs)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp, data


def jcall(app, *a, **k):
    resp, data = call(app, *a, **k)
    return resp.status, json.loads(data) if data else None


def add_video(app, name="a.mp4", analyzed=False):
    path = app.folder / name
    path.write_bytes(b"xyz")
    if analyzed:
        write_sidecar(
            path,
            VideoAnalysis(name, 20.0, "2026-01-01T00:00:00Z", "m", "A trip"),
        )
    return path


# --- security (T005) ----------------------------------------------------------


def test_bound_to_loopback_only(app):
    from scanner.web.server import create_server as make

    server = make(AppContext(app.folder, app.output_dir, TOKEN, FakeManager()), 0)
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.server_close()


@pytest.mark.parametrize(
    "host", ["evil.example:80", "127.0.0.1", "localhost", "127.0.0.1:1"]
)
def test_wrong_host_is_forbidden(app, host):
    assert call(app, "GET", "/api/videos", host=host)[0].status == 403


def test_localhost_host_is_accepted(app):
    assert call(app, "GET", "/api/job", host=f"localhost:{app.port}")[0].status == 200


def test_missing_or_wrong_token(app):
    assert call(app, "GET", "/api/job", token=False)[0].status == 401
    assert (
        call(app, "GET", "/api/job", token=False, headers={"X-Token": "nope"})[0].status
        == 401
    )


def test_query_token_only_for_page_and_films(app):
    resp, data = call(app, "GET", f"/?t={TOKEN}", token=False)
    assert resp.status == 200 and b"<html" in data.lower()
    assert call(app, "GET", f"/api/job?t={TOKEN}", token=False)[0].status == 401
    assert call(app, "GET", "/?t=wrong", token=False)[0].status == 401


def test_foreign_origin_is_forbidden_on_post(app):
    r = call(
        app, "POST", "/api/analyze", {}, headers={"Origin": "http://evil.example"}
    )[0]
    assert r.status == 403
    own = call(
        app,
        "POST",
        "/api/analyze",
        {},
        headers={"Origin": f"http://127.0.0.1:{app.port}"},
    )[0]
    assert own.status == 202


def test_oversized_body_is_rejected(app):
    status, data = jcall(app, "POST", "/api/analyze", raw_body=b"x" * (64 * 1024 + 1))
    assert status == 413 and "error" in data


@pytest.mark.parametrize("raw", [b"{not json", b"[1, 2]"])
def test_malformed_body(app, raw):
    assert jcall(app, "POST", "/api/analyze", raw_body=raw)[0] == 400


def test_unknown_route_and_error_shape(app):
    status, data = jcall(app, "GET", "/api/nothing")
    assert status == 404 and set(data) == {"error"}
    assert jcall(app, "POST", "/api/nothing", {})[0] == 404


def test_request_log_never_contains_the_token(app, caplog):
    caplog.set_level(logging.DEBUG)
    call(app, "GET", f"/?t={TOKEN}", token=False)
    assert TOKEN not in caplog.text


# --- videos, job, analyze, cancel (T013) ---------------------------------------


def test_videos_listing_with_states(app):
    add_video(app, "a.mp4", analyzed=True)
    add_video(app, "b.mp4")
    add_video(app, "c.mp4")
    app.manager_fake.states = {"v02": ("analyzing", None), "v03": ("failed", "boom")}
    status, data = jcall(app, "GET", "/api/videos")
    assert status == 200 and data["folder"] == str(app.folder)
    by_name = {v["name"]: v for v in data["videos"]}
    assert (
        by_name["a.mp4"]["state"] == "analyzed"
        and by_name["a.mp4"]["duration_seconds"] == 20.0
    )
    assert by_name["b.mp4"]["state"] == "analyzing"
    assert by_name["c.mp4"]["state"] == "failed" and by_name["c.mp4"]["error"] == "boom"
    assert set(by_name["a.mp4"]) == {
        "id",
        "name",
        "size_bytes",
        "duration_seconds",
        "state",
        "error",
    }


def test_listing_refreshes_on_each_call(app):
    assert jcall(app, "GET", "/api/videos")[1]["videos"] == []
    add_video(app, "a.mp4", analyzed=True)
    assert len(jcall(app, "GET", "/api/videos")[1]["videos"]) == 1


def test_stale_overlay_does_not_hide_a_sidecar_on_disk(app):
    add_video(app, "a.mp4", analyzed=True)
    app.manager_fake.states = {"v01": ("failed", "old")}
    assert jcall(app, "GET", "/api/videos")[1]["videos"][0]["state"] == "analyzed"


def test_analyze_starts_a_job(app):
    status, data = jcall(app, "POST", "/api/analyze", {})
    assert status == 202 and data["job"]["id"] == "j1"
    assert app.manager_fake.calls == [("analyze", None)]


def test_analyze_conflicts_and_nothing_to_do(app):
    app.manager_fake.error = JobBusyError(JOB)
    status, data = jcall(app, "POST", "/api/analyze", {})
    assert status == 409 and data["job"]["id"] == "j1"
    app.manager_fake.error = NothingToAnalyzeError("Every video is already analyzed.")
    assert jcall(app, "POST", "/api/analyze", {})[0] == 400


def test_job_endpoint(app):
    assert jcall(app, "GET", "/api/job") == (200, {"job": None})
    app.manager_fake.job = JOB
    assert jcall(app, "GET", "/api/job")[1]["job"]["id"] == "j1"


def test_cancel(app):
    status, data = jcall(app, "POST", "/api/job/cancel", {})
    assert status == 200 and data["job"]["kind"] == "cancel"
    app.manager_fake.error = NoJobRunningError("No job is running")
    assert jcall(app, "POST", "/api/job/cancel", {})[0] == 409


# --- sidecar and single video (T019) ----------------------------------------------


def test_sidecar_route(app):
    add_video(app, "a.mp4", analyzed=True)
    add_video(app, "b.mp4")
    status, data = jcall(app, "GET", "/api/videos/v01/sidecar")
    assert status == 200 and data["description"] == "A trip"
    assert jcall(app, "GET", "/api/videos/v02/sidecar")[0] == 404
    assert jcall(app, "GET", "/api/videos/v99/sidecar")[0] == 404


def test_unreadable_sidecar_is_422(app):
    path = add_video(app, "a.mp4")
    Path(str(path) + ".json").write_text("{broken")
    status, data = jcall(app, "GET", "/api/videos/v01/sidecar")
    assert status == 422 and "error" in data


def test_analyze_single_video(app):
    assert jcall(app, "POST", "/api/analyze", {"video": "v02"})[0] == 202
    assert app.manager_fake.calls == [("analyze", "v02")]
    app.manager_fake.error = RequestError("video", "Unknown video v99.")
    assert jcall(app, "POST", "/api/analyze", {"video": "v99"})[0] == 404
    assert jcall(app, "POST", "/api/analyze", {"video": 5})[0] == 400


# --- film routes (T025) -------------------------------------------------------------


def test_film_request_started(app):
    status, data = jcall(
        app, "POST", "/api/film", {"scenario": "A trip", "name": "t.mp4"}
    )
    assert status == 202 and data["job"]["kind"] == "film"
    request = app.manager_fake.calls[0][1]
    assert request.name == "t.mp4" and request.target_seconds == 60.0


def test_film_validation_error_names_the_field(app):
    status, data = jcall(app, "POST", "/api/film", {"scenario": "", "name": "t.mp4"})
    assert status == 400 and data["field"] == "scenario"
    assert app.manager_fake.calls == []


def test_film_exists_and_busy_and_no_videos(app):
    app.manager_fake.error = ExistsError(["t.mp4"])
    status, data = jcall(app, "POST", "/api/film", {"scenario": "x", "name": "t.mp4"})
    assert status == 409 and data == {"error": "exists", "names": ["t.mp4"]}
    app.manager_fake.error = JobBusyError(JOB)
    assert jcall(app, "POST", "/api/film", {"scenario": "x", "name": "t.mp4"})[0] == 409
    app.manager_fake.error = RequestError(
        "videos", "No analyzed videos. Analyze first."
    )
    status, data = jcall(app, "POST", "/api/film", {"scenario": "x", "name": "t.mp4"})
    assert status == 400 and "Analyze first" in data["error"]


def test_films_list_and_plan(app):
    (app.output_dir / "a.mp4").write_bytes(b"film")
    (app.output_dir / "a.plan.json").write_text('{"version": 1, "parts": []}')
    status, data = jcall(app, "GET", "/api/films")
    assert status == 200 and data["films"][0]["plan_name"] == "a.plan.json"
    (app.output_dir / "only.plan.json").write_text("{}")
    assert set(jcall(app, "GET", "/api/films")[1]["plans"]) == {
        "a.plan.json",
        "only.plan.json",
    }
    assert jcall(app, "GET", "/api/films/a.plan.json/plan")[1]["version"] == 1
    assert jcall(app, "GET", "/api/films/zzz.plan.json/plan")[0] == 404
    assert jcall(app, "GET", "/api/films/..%2Fx.plan.json/plan")[0] == 404


def test_film_file_full_range_and_download(app):
    (app.output_dir / "a.mp4").write_bytes(b"0123456789")
    resp, data = call(app, "GET", "/films/a.mp4")
    assert resp.status == 200 and data == b"0123456789"
    assert (
        resp.getheader("Content-Type") == "video/mp4"
        and resp.getheader("Accept-Ranges") == "bytes"
    )

    resp, data = call(app, "GET", "/films/a.mp4", headers={"Range": "bytes=2-4"})
    assert resp.status == 206 and data == b"234"
    assert resp.getheader("Content-Range") == "bytes 2-4/10"
    resp, data = call(app, "GET", "/films/a.mp4", headers={"Range": "bytes=-3"})
    assert resp.status == 206 and data == b"789"
    resp, data = call(app, "GET", "/films/a.mp4", headers={"Range": "bytes=5-"})
    assert data == b"56789"
    assert (
        call(app, "GET", "/films/a.mp4", headers={"Range": "bytes=50-60"})[0].status
        == 416
    )
    assert call(app, "GET", "/films/a.mp4", headers={"Range": "junk"})[0].status == 416

    resp, _ = call(app, "GET", "/films/a.mp4?download=1")
    assert "attachment" in resp.getheader("Content-Disposition")


def test_film_file_accepts_query_token(app):
    (app.output_dir / "a.mp4").write_bytes(b"x")
    assert call(app, "GET", f"/films/a.mp4?t={TOKEN}", token=False)[0].status == 200


@pytest.mark.parametrize(
    "name",
    ["..%2Fsecret.mp4", "a%5Cb.mp4", "%2EHidden.mp4", "nope.mp4", "a.txt", "a..b.mp4"],
)
def test_film_file_unsafe_or_unknown_names_are_404(app, name):
    (app.output_dir / "a..b.mp4").write_bytes(b"x")
    (app.output_dir.parent / "secret.mp4").write_bytes(b"x")
    assert call(app, "GET", f"/films/{name}")[0].status == 404


# --- clip export (T008) ----------------------------------------------------------


def add_plan(app, name="trip.plan.json"):
    (app.output_dir / name).write_text('{"version": 1, "parts": []}')


def test_clips_request_started(app):
    add_plan(app)
    status, data = jcall(
        app, "POST", "/api/clips", {"plan_name": "trip.plan.json", "folder": "out"}
    )
    assert status == 202 and data["job"]["kind"] == "clips"
    request = app.manager_fake.calls[0][1]
    assert request.plan_name == "trip.plan.json" and request.overwrite is False
    assert request.folder == (app.output_dir / "out").resolve()


@pytest.mark.parametrize(
    "body, field",
    [
        ({"plan_name": "nope.plan.json", "folder": "x"}, "plan_name"),
        ({"plan_name": "../x.plan.json", "folder": "x"}, "plan_name"),
        ({"plan_name": "trip.plan.json", "folder": ""}, "folder"),
        ({"plan_name": "trip.plan.json", "folder": "../x"}, "folder"),
        (
            {"plan_name": "trip.plan.json", "folder": "x", "overwrite": "yes"},
            "overwrite",
        ),
    ],
)
def test_clips_validation_errors_name_the_field(app, body, field):
    add_plan(app)
    status, data = jcall(app, "POST", "/api/clips", body)
    assert status == 400 and data["field"] == field
    assert app.manager_fake.calls == []


def test_clips_folder_inside_the_source_folder_is_refused(app):
    add_plan(app)
    status, data = jcall(
        app,
        "POST",
        "/api/clips",
        {"plan_name": "trip.plan.json", "folder": str(app.folder / "clips")},
    )
    assert status == 400 and data["field"] == "folder" and app.manager_fake.calls == []


def test_clips_exists_busy_and_plan_errors(app):
    add_plan(app)
    body = {"plan_name": "trip.plan.json", "folder": "out"}
    app.manager_fake.error = ExistsError(["01_a.mp4", "clips.txt"])
    assert jcall(app, "POST", "/api/clips", body) == (
        409,
        {"error": "exists", "names": ["01_a.mp4", "clips.txt"]},
    )
    app.manager_fake.error = JobBusyError(JOB)
    status, data = jcall(app, "POST", "/api/clips", body)
    assert status == 409 and data["job"]["id"] == "j1"
    app.manager_fake.error = RequestError("plan_name", "plan has no parts")
    status, data = jcall(app, "POST", "/api/clips", body)
    assert status == 400 and data["field"] == "plan_name"


def test_clips_route_is_protected_like_the_other_posts(app):
    add_plan(app)
    body = {"plan_name": "trip.plan.json", "folder": "out"}
    assert call(app, "POST", "/api/clips", body, token=False)[0].status == 401
    assert (
        call(
            app, "POST", "/api/clips", body, headers={"Origin": "http://evil.example"}
        )[0].status
        == 403
    )
    assert (
        call(app, "POST", "/api/clips", body, host="evil.example:80")[0].status == 403
    )

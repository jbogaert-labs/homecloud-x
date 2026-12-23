# ruff: noqa: F811 - fixtures shared with test_camera.py
"""Camera recorder 1.3.0: smooth live video, masks, schedule, timelapse and the webhook. The
recorder runs in this process with a real ffmpeg; a file plays the part of the camera."""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select

from app import camera
from app.models import Notification
from app.routers import camera as routes
from tests.factories import maker
from tests.test_camera import (
    ADMIN_API,
    API,
    TOKEN,
    _aan,
    _segment,
    data,  # noqa: F401 - fixtures
    op,
    recorder,  # noqa: F401
    rt,  # noqa: F401
)
from tests.test_files import new_user

pytestmark = pytest.mark.anyio
BRUSSELS = ZoneInfo("Europe/Brussels")
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def at(text: str, zone=UTC) -> float:
    return datetime.fromisoformat(text).replace(tzinfo=zone).timestamp()


@pytest.fixture(scope="module")
def film(tmp_path_factory) -> Path:
    """Ten seconds of moving video with a keyframe every second."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg ontbreekt")
    out = tmp_path_factory.mktemp("film") / "cam.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=10:size=320x180:rate=10",
         "-c:v", "libx264", "-g", "10", "-bf", "0", "-pix_fmt", "yuv420p", str(out)],
        check=True, timeout=60,
    )  # fmt: skip
    return out


@pytest.fixture
def live(film, monkeypatch):
    monkeypatch.setattr(op, "ALLOW_FILE", True)
    monkeypatch.setattr(op, "FFMPEG", "ffmpeg")
    monkeypatch.setattr(op, "LIVE_LINGER_S", 1.0)
    return f"file:{film}"


# --- masks and schedule --------------------------------------------------------------------------


def test_mask_ignores_motion_in_its_cells():
    keep = op.mask_pixels([0])
    assert keep is not None and keep.count(0) == 100 and op.mask_pixels([]) is None
    still = bytearray(op.DETECT_W * op.DETECT_H)
    corner = bytearray(still)
    middle = bytearray(still)
    for y in range(10):
        for x in range(10):
            corner[y * op.DETECT_W + x] = 200
            middle[(y + 40) * op.DETECT_W + x + 80] = 200

    def sees(frame: bytearray, mask: bytes | None) -> bool:
        m = op.Motion(0.5, 25, 1, 5, mask)
        m.feed(bytes(still), 0)
        return m.feed(bytes(frame), 1)[0] == "start"

    assert sees(corner, None) and not sees(corner, keep) and sees(middle, keep)
    # Everything masked: never motion, and no division by zero
    assert not sees(middle, op.mask_pixels(list(range(144))))


def test_settings_are_checked_and_old_ones_still_work():
    cam = op.clean_camera({"id": "tuin", "url": "rtsp://x/"})
    assert cam["motion"]["mask"] == [] and cam["webhook"] is False
    assert cam["schedule"] == {"enabled": False, "applies": "all", "blocks": []}
    assert cam["timelapse"] == {"enabled": False, "interval_s": 60, "keep_days": 90}
    cam = op.clean_camera(
        {"id": "a", "url": "rtsp://x/", "motion": {"mask": [5, 5, 143, 144, -1, True, "x"]}}
    )
    assert cam["motion"]["mask"] == [5, 143]
    for blocks in ([], [{"days": [], "from": "08:00", "to": "09:00"}],
                   [{"days": [1], "from": "8", "to": "09:00"}], ["x"]):  # fmt: skip
        with pytest.raises(ValueError, match="schema"):
            op.clean_camera(
                {"id": "a", "url": "rtsp://x/", "schedule": {"enabled": True, "blocks": blocks}}
            )
    conf = op.clean_config({"cameras": [], "timezone": "Europe/Brussels"})
    assert conf["timezone"] == "Europe/Brussels"
    assert op.clean_config({"cameras": []}, conf)["timezone"] == "Europe/Brussels"
    assert op.clean_config({"cameras": [], "timezone": "../etc"})["timezone"] == ""


def test_schedule_in_local_time_and_past_midnight():
    # 21 December 2026 is a Monday
    night = {"enabled": True, "applies": "all",
             "blocks": [{"days": [0], "from": "22:00", "to": "06:00"}]}  # fmt: skip
    yes = ["2026-12-21T22:00", "2026-12-21T23:59", "2026-12-22T05:59"]
    no = ["2026-12-21T21:59", "2026-12-21T05:00", "2026-12-22T06:00", "2026-12-22T23:00"]
    assert all(op.in_schedule(night, at(t, BRUSSELS), BRUSSELS) for t in yes)
    assert not any(op.in_schedule(night, at(t, BRUSSELS), BRUSSELS) for t in no)
    # Sunday night runs into Monday; the same begin and end is the whole day
    night["blocks"] = [{"days": [6], "from": "22:00", "to": "06:00"}]
    assert op.in_schedule(night, at("2026-12-21T03:00", BRUSSELS), BRUSSELS)
    night["blocks"] = [{"days": [0], "from": "00:00", "to": "00:00"}]
    assert op.in_schedule(night, at("2026-12-21T13:00", BRUSSELS), BRUSSELS)
    assert not op.in_schedule(night, at("2026-12-22T13:00", BRUSSELS), BRUSSELS)
    assert op.in_schedule({**night, "enabled": False}, 0, UTC)


def test_recording_stops_and_starts_with_the_schedule(data, live, monkeypatch):  # noqa: F811
    monkeypatch.setattr(op, "SCHEDULE_S", 0.1)
    open_now = [False]
    monkeypatch.setattr(op, "in_schedule", lambda *_: open_now[0])
    block = {"days": [0], "from": "08:00", "to": "09:00"}
    cam = op.clean_camera(
        {"id": "tuin", "url": live, "mode": "continu",
         "schedule": {"enabled": True, "blocks": [block]}}
    )  # fmt: skip
    worker = op.Worker(cam, op.Events(data / "events.db"))

    def until(test) -> bool:
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if test():
                return True
            time.sleep(0.1)
        return False

    worker.start()
    try:
        assert until(lambda: worker.status()["live_at"])  # live always works
        st = worker.status()
        assert st["paused"] and st["watching"] and not st["recording"] and not st["motion"]
        open_now[0] = True
        assert until(lambda: worker.status()["recording"] and worker.status()["motion"])
        open_now[0] = False
        assert until(lambda: not worker.status()["recording"])
        assert until(lambda: not worker.status()["motion"])
        assert "record" not in worker.status()["errors"]
    finally:
        worker.shutdown()


# --- smooth live ---------------------------------------------------------------------------------


def _boxes(raw: bytes) -> list[bytes]:
    out, i = [], 0
    while i + 8 <= len(raw):
        size, name = struct.unpack(">I4s", raw[i : i + 8])
        out.append(name)
        i += size
    return out


def _watch(url: str, size: int = 60_000) -> bytes:
    got = b""
    with httpx.stream("GET", url, headers=AUTH, timeout=20) as r:
        assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
        for chunk in r.iter_raw():
            got += chunk
            if len(got) >= size:
                break
    return got


def test_live_video_is_shared_and_starts_at_a_keyframe(recorder, live, tmp_path):  # noqa: F811
    rec, url = recorder
    rec.store.save({"cameras": [{"id": "tuin", "url": live}]})
    first = _watch(f"{url}/cameras/tuin/live.mp4")
    stream = rec.live[("tuin", "sub")]
    pid = stream.proc.pid
    second = _watch(f"{url}/cameras/tuin/live.mp4")
    assert rec.live[("tuin", "sub")].proc.pid == pid  # one ffmpeg for both
    for n, raw in enumerate((first, second)):
        assert _boxes(raw)[:4] == [b"ftyp", b"moov", b"moof", b"mdat"]
        path = tmp_path / f"{n}.mp4"
        path.write_bytes(raw)
        # Decodes from the first picture without errors about missing references
        out = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "5", "-f", "null", "-"],
            capture_output=True, text=True, timeout=30,
        )  # fmt: skip
        assert out.returncode == 0 and "reference" not in out.stderr, out.stderr
        key = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "packet=flags", "-of", "csv=p=0",
             "-read_intervals", "%+#1", str(path)],
            capture_output=True, text=True, timeout=30,
        )  # fmt: skip
        assert key.stdout.startswith("K")
    end = time.monotonic() + 10
    while stream.proc.poll() is None and time.monotonic() < end:
        time.sleep(0.1)
    assert stream.proc.poll() is not None  # nobody watches any more


def test_live_video_that_does_not_start(recorder, live, tmp_path):  # noqa: F811
    rec, url = recorder
    rec.store.save({"cameras": [{"id": "tuin", "url": f"file:{tmp_path}/weg.mp4"}]})
    r = httpx.get(f"{url}/cameras/tuin/live.mp4", headers=AUTH, timeout=20)
    assert r.status_code == 502 and r.json()["error"] == "live_failed"
    assert httpx.get(f"{url}/cameras/tuin/live.mp4").status_code == 401


# --- timelapse -----------------------------------------------------------------------------------


def _picture(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=1",
         "-frames:v", "1", str(path)],
        check=True, timeout=30,
    )  # fmt: skip


def _length(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True, timeout=30,
    )  # fmt: skip
    return float(out.stdout)


def test_timelapse_pictures_video_and_cleanup(recorder, live, tmp_path):  # noqa: F811
    rec, url = recorder
    lapse = rec.janitor.lapse
    cam = {"id": "tuin", "url": "rtsp://x/", "timelapse": {"enabled": True, "interval_s": 10}}
    rec.store.save({"timezone": "Europe/Brussels", "cameras": [cam]})
    image = op.DATA / "live" / "tuin.jpg"
    _picture(image)
    now = at("2026-12-21T23:30")  # already Tuesday in Brussels
    for i in range(30):
        os.utime(image, (now + i * 5, now + i * 5))
        lapse.round(now + i * 5)  # every second round is too early
    lapse.round(now + 1000)  # the camera gives no picture any more
    assert [(d["day"], d["images"], d["ready"]) for d in lapse.days("tuin")] == [
        ("2026-12-22", 15, False)
    ]

    # Today: made while it plays
    r = httpx.get(f"{url}/cameras/tuin/timelapse/2026-12-22.mp4", headers=AUTH, timeout=30)
    assert r.status_code == 200
    (tmp_path / "a.mp4").write_bytes(r.content)
    assert _length(tmp_path / "a.mp4") == pytest.approx(15 / 25, abs=0.1)
    assert not any((op.DATA / "tmp").iterdir())

    # The day after: one video, the pictures are gone, and seeking works
    lapse.build(rec.store.config["cameras"], now + 86400)
    row = lapse.days("tuin")[0]
    assert row["ready"] and row["images"] == 0 and row["bytes"] > 0
    r = httpx.get(
        f"{url}/cameras/tuin/timelapse/2026-12-22.mp4", headers={**AUTH, "Range": "bytes=0-9"}
    )
    assert r.status_code == 206 and len(r.content) == 10
    r = httpx.get(f"{url}/cameras/tuin/timelapse/2026-12-20.mp4", headers=AUTH)
    assert r.status_code == 404 and r.json()["error"] == "no_recording"

    lapse.prune("tuin", 90, now + 80 * 86400)
    assert lapse.days("tuin")
    lapse.prune("tuin", 90, now + 95 * 86400)
    assert not lapse.days("tuin") and not lapse.folder("tuin").exists()


def test_timelapse_takes_the_sharper_recording(recorder, live, film):  # noqa: F811
    rec, _ = recorder
    cam = {"id": "tuin", "url": "rtsp://x/", "timelapse": {"enabled": True, "interval_s": 60}}
    rec.store.save({"cameras": [cam]})
    image = op.DATA / "live" / "tuin.jpg"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"small")
    now = time.time()
    seg = _segment(op.DATA, "tuin", int(now) - 20, seconds=20)
    shutil.copyfile(film, seg)
    rec.janitor.lapse.round(now)
    (picture,) = rec.janitor.lapse._images("tuin", op.day_of(now))
    assert picture.read_bytes()[:2] == b"\xff\xd8"


def test_a_day_that_cannot_be_made_does_not_block_the_others(recorder, live):  # noqa: F811
    rec, _ = recorder
    lapse = rec.janitor.lapse
    bad = lapse.folder("tuin") / "2026-12-01" / "5.jpg"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"geen beeld")
    _picture(lapse.folder("tuin") / "2026-11-30" / "5.jpg")
    for _ in range(2):
        lapse.build([{"id": "tuin"}], at("2026-12-22T12:00"))
    assert [(d["day"], d["ready"]) for d in lapse.days("tuin")] == [("2026-11-30", True)]


# --- the platform --------------------------------------------------------------------------------


async def test_platform_passes_live_and_timelapse_on(
    client,
    admin,
    settings,
    rt,
    recorder,
    live,
    monkeypatch,  # noqa: F811
):
    rec, url = recorder
    headers, _ = admin
    await _aan(client, headers, url)
    lapse = {"enabled": True, "interval_s": 60}
    body = {"cameras": [{"id": "tuin", "name": "Tuin/achter", "url": live, "timelapse": lapse}]}
    r = await client.put(f"{ADMIN_API}/config", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert rec.store.config["timezone"] == settings.timezone  # sent along by the platform

    listed = (await client.get(f"{API}/cameras", headers=headers)).json()
    assert listed["stream"] is True and listed["cameras"][0]["timelapse"] is True
    media = f"{API}/media/{listed['key']}/tuin"

    # The permission is checked again while the video runs: this one never ends by itself
    monkeypatch.setattr(routes, "RECHECK_S", 0.5)
    seen = []
    real = camera.check_media_key

    async def check(session, conf, key, cam):
        seen.append(cam)
        if len(seen) > 2:
            rec.store.save({"cameras": []})
            camera.forget()
        await real(session, conf, key, cam)

    monkeypatch.setattr(camera, "check_media_key", check)
    r = await client.get(f"{media}/live.mp4")
    assert r.status_code == 200 and r.content[4:8] == b"ftyp" and len(seen) == 3
    assert (await client.get(f"{API}/media/vals/tuin/live.mp4")).status_code == 403
    assert (await client.get(f"{media}/live.mp4", params={"quality": "x"})).status_code == 422
    monkeypatch.setattr(camera, "check_media_key", real)
    await client.put(f"{ADMIN_API}/config", json=body, headers=headers)

    _picture(rec.janitor.lapse.folder("tuin") / "2026-12-01" / "5.jpg")
    rec.janitor.lapse.build([{"id": "tuin"}], time.time())
    r = await client.get(f"{API}/cameras/tuin/timelapse", headers=headers)
    assert [d["day"] for d in r.json()["days"]] == ["2026-12-01"]
    r = await client.get(f"{media}/timelapse/2026-12-01.mp4", params={"download": 1})
    assert r.status_code == 200 and "Tuin-achter 2026-12-01.mp4" in r.headers["content-disposition"]
    assert (await client.get(f"{media}/timelapse/..%2Fx.mp4")).status_code == 404

    user = await new_user(client, headers, "sam@example.com")
    r = await client.get(f"{API}/cameras/tuin/timelapse", headers=user)
    assert r.status_code == 404  # not visible to everyone
    path = f"{ADMIN_API}/cameras/tuin/timelapse/2026-12-01"
    assert (await client.delete(path, headers=user)).status_code == 403
    assert (await client.delete(path, headers=headers)).status_code == 200
    assert (await client.delete(path, headers=headers)).status_code == 404


class Hook:
    """Takes the place of httpx for the webhook only."""

    def __init__(self, monkeypatch, status: int = 204) -> None:
        self.got: list[httpx.Request] = []
        self.status = status
        real = httpx.AsyncClient

        def answer(request: httpx.Request) -> httpx.Response:
            self.got.append(request)
            if self.status == 0:
                raise httpx.ConnectError("weg")
            return httpx.Response(self.status)

        def make(**kw):
            if kw.get("timeout") == 8.0:
                kw["transport"] = httpx.MockTransport(answer)
            return real(**kw)

        monkeypatch.setattr(camera.httpx, "AsyncClient", make)


async def test_webhook_and_schedule_for_notifications(
    client,
    admin,
    settings,
    rt,
    recorder,
    monkeypatch,  # noqa: F811
):
    rec, url = recorder
    headers, _ = admin
    await _aan(client, headers, url)
    test = f"{ADMIN_API}/webhook/test"
    assert (await client.post(test, headers=headers)).status_code == 409  # no address yet
    values = {"webhook_url": "http://192.168.1.9/api/webhook/x", "webhook_token": "geheim"}
    r = await client.put(
        "/api/v1/admin/plugins/camera/options", json={"values": values}, headers=headers
    )
    assert r.status_code == 200, r.text
    hook = Hook(monkeypatch)
    assert (await client.post(test, headers=headers)).status_code == 200
    assert hook.got[0].headers["authorization"] == "Bearer geheim"
    hook.status = 500
    r = await client.post(test, headers=headers)
    assert r.status_code == 502 and "500" in r.json()["detail"]["message"]
    hook.status = 0
    r = await client.post(test, headers=headers)
    assert r.status_code == 502 and "192.168" not in r.text
    hook.status = 204
    hook.got.clear()

    # "quiet" never falls in its schedule now: neither a notification nor a webhook
    day = (datetime.now(ZoneInfo(settings.timezone)).weekday() + 3) % 7
    never = {"enabled": True, "applies": "notify",
             "blocks": [{"days": [day], "from": "10:00", "to": "10:01"}]}  # fmt: skip
    cams = [
        {"id": "tuin", "url": "rtsp://x/", "notify": True, "webhook": True},
        {"id": "stil", "url": "rtsp://x/", "notify": True, "webhook": True, "schedule": never},
        {"id": "bel", "url": "rtsp://x/", "notify": True},
    ]
    r = await client.put(f"{ADMIN_API}/config", json={"cameras": cams}, headers=headers)
    assert r.status_code == 200, r.text
    await camera.poll_once(settings)
    now = time.time()
    rec.events.start("tuin", now - 3600, 0.1)  # too long ago for the webhook
    for cam in ("tuin", "stil", "bel"):
        rec.events.start(cam, now, 0.1)
    await camera.poll_once(settings)
    import json

    (sent,) = [json.loads(r.content) for r in hook.got]
    assert sent["event"] == "motion" and sent["camera"] == {"id": "tuin", "name": "tuin"}
    assert sent["path"] == f"/camera?c=tuin&t={int(now)}"
    async with maker(settings)() as s:
        rows = (await s.scalars(select(Notification).where(Notification.kind == "camera"))).all()
    assert sorted(n.params["camera"] for n in rows) == ["bel", "tuin"]

    # A webhook that fails does not stop the notifications or the next round
    hook.status = 0
    rec.events.start("tuin", time.time(), 0.1)
    await camera.poll_once(settings)
    hook.status = 204
    hook.got.clear()
    await camera.poll_once(settings)
    assert not hook.got

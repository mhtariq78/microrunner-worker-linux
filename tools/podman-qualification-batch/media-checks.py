"""Synthetic, loopback-only control-plane checks; never a live-media attestation."""
from contextlib import contextmanager
import http.client
import ipaddress
import json
import runpy
import threading
import unittest
from pathlib import Path

import meeting_server
from meeting_events import MeetingError
from screen_server import ScreenRooms
from test_group import Tests

ROOT = Path(__file__).resolve().parent
ORIGIN = ipaddress.ip_network("127.0.0.0/8")
SDP = "v=0\r\n"
MISSING = object()


@contextmanager
def meeting(mode):
    with meeting_server.make_server(("127.0.0.1", 0), mode, ORIGIN,
                                    lambda h: h.get("X-Fixture") == "yes") as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()

        def request(route, body=MISSING, key=None, seat="a", status=200, fixture=True):
            h = {"Origin": server.origin}
            if fixture:
                h["X-Fixture"] = "yes"
            if key:
                h.update({"Authorization": "Bearer " + key, "X-Meeting-Client": seat * 32})
            data = None
            if body is not MISSING:
                h["Content-Type"] = "application/json"
                data = json.dumps(body).encode("ascii")
            conn = http.client.HTTPConnection(*server.server_address, timeout=3)
            try:
                conn.request("GET" if data is None else "POST", "/api/meeting/" + route, data, h)
                result = conn.getresponse()
                assert result.status == status, (route, result.status, status)
                return json.loads(result.read(32768))
            finally:
                conn.close()
        try:
            yield request
        finally:
            server.shutdown()
            thread.join(timeout=2)
            assert not thread.is_alive()


def one_to_one(mode):
    with meeting(mode) as req:
        assert req("health") == {"status": "ready", "mode": mode}
        req("create", {"mode": mode}, status=401, fixture=False)
        session = req("create", {"mode": mode}, status=201)
        host, guest = session["host_token"], session["guest_token"]
        req("session", key=guest, seat="b")
        req("session", key=guest, seat="c", status=409)
        if mode == "text":
            req(mode, {"text": "Synthetic batch text"}, host)
            assert any(row.get("text") == "Synthetic batch text" for row in req(mode, key=guest, seat="b")["events"])
        else:
            offer = {"type": "offer", "sdp": SDP}
            req(mode, offer, host)
            assert req(mode, key=guest, seat="b")["events"][0]["sdp"] == SDP
            assert req(mode, key=host)["events"] == []
            req(mode, {"type": "answer", "sdp": SDP}, guest, "b")
            req(mode, {"type": "ice", "candidate": None}, guest, "b")
            assert [item["type"] for item in req(mode, key=host)["events"]] == ["answer", "ice"]
            req(mode, {"type": "offer"}, host, status=400)
        req("close", {}, guest, "b", status=403)
        req("close", {}, host)
        req(mode, key=guest, seat="b", status=401)


def group_call(mode):
    def assertions(req, _server, keys, seats):
        for i, key in enumerate(keys):
            assert req("ready", {"active": True}, key, seat=chr(97 + i))["epoch"] == 1
        signal = {"to": seats[1], "signal": {"type": "offer", "sdp": SDP}}
        assert req("signal", signal, keys[0])["target_epoch"] == 1
        assert req("events?after=0", key=keys[2], seat="c")["events"] == []
        assert req("events?after=0", key=keys[1], seat="b")["events"][0]["from"] == seats[0]
        req("ready", {"active": False}, keys[1], seat="b")
        req("signal", signal, keys[0], expect=409)
    Tests().round(mode, assertions)


def screen_share():
    rooms = ScreenRooms(2)
    key = rooms.create()["key"]
    room, presenter = rooms.authorize(key, "a" * 32)
    viewer_key = next(k for k in room["seats"] if k != key)
    _, viewer = rooms.authorize(viewer_key, "b" * 32)
    rooms.ready(room, presenter, True)
    rooms.ready(room, viewer, True)
    assert rooms.signal(room, presenter, {"to": viewer["id"], "signal": {"type":"offer","sdp":SDP}})["target_epoch"] == 1
    try:
        rooms.signal(room, viewer, {"to": presenter["id"], "signal": {"type":"offer","sdp":SDP}})
    except MeetingError as exc:
        assert exc.status == 403
    else:
        raise AssertionError("Viewer was allowed to publish an offer")


def denied(fn, status):
    try:
        fn()
    except MeetingError as exc:
        assert exc.status == status
    else:
        raise AssertionError("Unexpected access to synthetic fixture")


def one_to_one_meetup():
    from meetup import Coordinator, ScreenRoomAdapter
    from multimedia import MediaRooms
    from types import SimpleNamespace
    children = {name: SimpleNamespace(rooms=rooms) for name, rooms in {
        "multimedia": MediaRooms(), "voice": meeting_server.Rooms(),
        "video": meeting_server.Rooms(), "screen-share": ScreenRoomAdapter(ScreenRooms(2)),
    }.items()}
    parent = Coordinator(children)
    host = parent.create()["key"]
    owner = parent.session(host, "a" * 32)
    guest = owner["guest"]
    visitor = parent.session(guest, "b" * 32)
    assert owner["role"] == "host" and visitor["role"] == "guest"
    assert set(owner["channels"]) == set(visitor["channels"]) == set(children)
    assert all(owner["channels"][c] != visitor["channels"][c] for c in children)
    denied(lambda: parent.session(guest, "b" * 32, close=True), 403)
    assert parent.session(host, "a" * 32, close=True)["closed"]
    assert not parent.keys and not parent.cleaner.channels
    denied(lambda: parent.session(guest, "b" * 32), 401)


def group_meetup():
    from group_meetup import Compound
    from group_server import Groups
    from types import SimpleNamespace
    children = {name: SimpleNamespace(rooms=Groups(name)) for name in ("text","multimedia","voice","video")}
    children["screen-share"] = SimpleNamespace(rooms=ScreenRooms(4))
    parent = Compound(children)
    host = parent.create(4)["key"]
    owner = parent.session(host, "a" * 32)
    assert owner["capacity"] == 4 and owner["host"]
    guests = [parent.session(owner["invite"], seat * 32) for seat in "bcd"]
    assert len({g["seat_key"] for g in guests}) == 3
    assert all(set(x["channels"]) == set(children) for x in [owner, *guests])
    denied(lambda: parent.session(owner["invite"], "e" * 32), 409)
    denied(lambda: parent.session(guests[0]["seat_key"], "b" * 32, close=True), 403)
    assert parent.session(host, "a" * 32, close=True)["closed"]
    assert not parent.keys and all(not child.rooms.keys for child in children.values())


def streaming_route_health():
    import sqlite3
    import mr_streaming_health as health
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE worker_streaming_health(worker_id TEXT, checked INT, report TEXT)")
        assert "no recent" in health.reason(db, "test", "voice-call", 1000)
        report = dict.fromkeys(health.SERVICES, "local_listener")
        report["voice-call"] = "tunnel_offline"
        report["video-call"] = "local_origin_down"
        db.execute("INSERT INTO worker_streaming_health VALUES (?, ?, ?)", ("test", 985, json.dumps(report)))
        assert "connector not running" in health.reason(db, "test", "voice-call", 1000)
        assert "not listening" in health.reason(db, "test", "video-call", 1000)
        assert "public route not verified" in health.reason(db, "test", "screen-share", 1000)
        assert "no recent" in health.reason(db, "test", "screen-share", 1100)

def test_case(case, fn, level):
    try:
        fn()
        row = {"service":case,"result":"pass","evidence_scope":level,"live_eligible":False}
    except (AssertionError, ValueError, OSError, KeyError, MeetingError) as exc:
        # Do not print request bodies, participant tokens, or opaque exception details.
        row = {"service":case,"result":"fail","evidence_scope":level,"error_type":type(exc).__name__,
               "live_eligible":False}
    print("MEDIA_CASE " + json.dumps(row, sort_keys=True), flush=True)
    return row["result"] == "pass"


if __name__ == "__main__":
    assert __debug__
    assert sorted(name.name for name in Path("/sys/class/net").iterdir()) == ["lo"]
    cases = [
        ("text-chat", lambda: one_to_one("text"), "loopback HTTP chat"),
        ("voice-call", lambda: one_to_one("voice"), "loopback HTTP signaling only"),
        ("video-call", lambda: one_to_one("video"), "loopback HTTP signaling only"),
        ("multimedia-messaging", lambda: runpy.run_path(str(ROOT / "test_multimedia.py")), "synthetic image, audio and video attachment bytes"),
        ("group-text-chat", Tests().test_text, "four-seat loopback chat"),
        ("group-multimedia-chat", Tests().test_multimedia, "four-seat loopback attachments"),
        ("group-voice-call", lambda: group_call("voice"), "four-seat loopback signaling only"),
        ("group-video-call", lambda: group_call("video"), "four-seat loopback signaling only"),
        ("screen-share", screen_share, "presenter and viewer signaling roles only"),
        ("one-to-one-meetup", one_to_one_meetup, "synthetic child-room admission and teardown"),
        ("group-meetup", group_meetup, "synthetic four-seat composite admission and teardown"),
        ("streaming-route-health", streaming_route_health, "synthetic missing, stale and offline tunnel/relay readiness gate"),
    ]
    checks = [test_case(*case) for case in cases]
    raise SystemExit(0 if all(checks) else 1)

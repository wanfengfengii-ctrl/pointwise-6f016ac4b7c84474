"""Fault controls for HTTP requests against an in-process museum test server."""
import os
import sqlite3
import unittest
from contextlib import contextmanager
from http.client import RemoteDisconnected
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from sessions.http import MuseumRequestHandler, initialize_runtime
from demo import local_server
from tests.support import MuseumCase, Pause


@contextmanager
def deny_database(path):
    """Deny new SQLite opens of this test database, including URI opens."""
    target = Path(path).resolve()
    connect = sqlite3.connect

    def guarded(database, *args, **kwargs):
        location = os.fsdecode(database)
        if location.startswith("file:"):
            location = unquote(urlsplit(location).path)
        if location != ":memory:" and Path(location).resolve() == target:
            raise sqlite3.OperationalError("fixture: database unavailable")
        return connect(database, *args, **kwargs)

    with patch.object(sqlite3, "connect", guarded):
        yield


def matches(handler, method, path):
    return handler.command == method and urlsplit(handler.path).path == path


@contextmanager
def hold_request(path, method="POST"):
    """Pause the next matching request before the application sees it."""
    gate = Pause("http.request", path)
    handle = MuseumRequestHandler._handle

    def delayed(handler, route, *, with_body=False):
        if matches(handler, method, path):
            gate("http.request", path)
        return handle(handler, route, with_body=with_body)

    with patch.object(MuseumRequestHandler, "_handle", delayed):
        try:
            yield gate
        finally:
            gate.resume.set()


@contextmanager
def lose_success_reply(path, method="POST"):
    """Close one connection after its handler produces a 200 and before sending it."""
    dropped = Event()
    guard = Lock()
    respond = MuseumRequestHandler._respond

    def filtered(handler, status, data):
        if status == 200 and matches(handler, method, path):
            with guard:
                if not dropped.is_set():
                    handler.close_connection = True
                    dropped.set()
                    return
        return respond(handler, status, data)

    with patch.object(MuseumRequestHandler, "_respond", filtered):
        yield dropped


class FixtureSmoke(MuseumCase):
    def test_v1_transport_and_store_controls(self):
        self.open_day()
        self.command()
        with hold_request("/plays") as gate:
            pending = self.post_later("/plays", session_id="S", terminal_id="hall-a", command_id="C")
            self.wait_for(gate)
            self.assertEqual(self.handover("before")["playback"], [])
            gate.resume.set()
            status, played = pending.result(timeout=10)
        self.assertEqual(status, 200)
        self.assertEqual((played["start"], played["end"]), (0, 2))

        with deny_database(Path(self.directory) / "control.sqlite3"):
            report = self.report(played)
            self.rejects("POST", "/commands", 503, "storage_failure",
                         session_id="S", segment_id="pause", request_id="D")
        with deny_database(Path(self.directory) / "playback.sqlite3"):
            self.command("D", "pause")
            self.rejects("POST", "/reports", 503, "storage_failure", performance_id=played["performance_id"])
        self.receive(report)
        self.confirm(report)

        with lose_success_reply("/plays") as dropped:
            with self.assertRaises(RemoteDisconnected):
                self.play("D")
            self.assertTrue(dropped.is_set())
        self.reopen()
        resumed = self.play("D")
        self.assertEqual((resumed["start"], resumed["end"], resumed["actual_order"]), (2, 3, 2))
        performed = [entry["data"] for entry in self.handover("after")["playback"]
                     if entry["kind"] == "performed"]
        self.assertEqual(performed, [played, resumed])


def _confirmed_day(client, session_id):
    client.call("POST", "/revisions", {
        "script_id": "rocks", "revision_id": f"rocks-{session_id}",
        "segments": [
            {"segment_id": "intro", "kind": "speech", "text": "请听介绍。", "beats": 2},
            {"segment_id": "pause", "kind": "silence", "beats": 1},
        ],
    })
    proof = client.call("POST", "/proofs", {"revision_id": f"rocks-{session_id}", "window": 5})
    client.call("POST", "/sessions", {
        "session_id": session_id, "proof_id": proof["proof_id"], "terminal_id": "hall-a",
    })
    command = client.call("POST", "/commands", {
        "session_id": session_id, "segment_id": "intro", "request_id": f"go-{session_id}",
    })
    played = client.call("POST", "/plays", {
        "session_id": session_id, "terminal_id": "hall-a", "command_id": command["command_id"],
    })
    report = client.call("POST", "/reports", {"performance_id": played["performance_id"]})
    client.call("POST", "/report-receipts", {"session_id": session_id, "report": report})
    client.call("POST", "/confirmations",
                {"session_id": session_id, "report_id": report["report_id"]})
    return played


class CorrectionFixtureSmoke(unittest.TestCase):
    """自检：延迟请求、断开单个业务库与丢失成功应答（仅用临时业务库）。"""

    def test_correction_pair_fault_drill(self):
        with TemporaryDirectory(prefix="correction-fixture-") as location:
            runtime = initialize_runtime(location)
            with _local(runtime) as client:
                played = _confirmed_day(client, "S")
                pair_body = {
                    "pair_id": "E", "session_id": "S",
                    "original_performance_id": played["performance_id"],
                    "announcement_text": "勘误：标本发现于 1912 年。",
                    "playback_text": "更正为一九一二年。", "beats": 2,
                }
                client.call("POST", "/correction-pairs", pair_body)

                # 公告首发时终端库无法打开，且成功应答丢失；事实仍成立。
                with deny_database(Path(location) / "playback.sqlite3"):
                    with lose_success_reply("/correction-pairs/E/publish"):
                        try:
                            client.call("POST", "/correction-pairs/E/publish",
                                        {"request_id": "pub-e"})
                        except RemoteDisconnected:
                            pass
                    view = client.call("GET", "/correction-pairs/E")
                self.assertIsNotNone(view["announcement_receipt"])
                # 终端临时停办后，核回公告首执，补讲仍可兑现。
                announcement = client.call("POST", "/correction-pairs/E/publish",
                                           {"request_id": "pub-e"})
                correction = client.call("POST", "/correction-pairs/E/play", {
                    "request_id": "play-e", "terminal_id": "hall-a",
                })
                self.assertEqual((correction["start"], correction["end"]), (2, 4))
                # 任一处已公开即拒撤。
                status, body = client.request("POST", "/correction-pairs/E/withdraw",
                                              {"request_id": "w-e"})
                self.assertEqual((status, body), (409, {"error": "already_public"}))

                # 另一场：两处均未公开，撤办期间终端库不可用先 202，恢复后办成。
                played_b = _confirmed_day(client, "T")
                client.call("POST", "/correction-pairs", {
                    "pair_id": "F", "session_id": "T",
                    "original_performance_id": played_b["performance_id"],
                    "announcement_text": "勘误二。", "playback_text": "补讲二。", "beats": 1,
                })
                with deny_database(Path(location) / "playback.sqlite3"):
                    status, _ = client.request("POST", "/correction-pairs/F/withdraw",
                                               {"request_id": "w-f"})
                    self.assertEqual(status, 202)
                withdrawn = client.call("POST", "/correction-pairs/F/withdraw",
                                        {"request_id": "w-f"})
                self.assertEqual(withdrawn["pair_id"], "F")
                # 重开后原定刊发与补讲均失格，拍轴保持原样。
            with _local(initialize_runtime(location)) as reopened:
                status, _ = reopened.request("POST", "/correction-pairs/F/publish",
                                             {"request_id": "pub-f"})
                self.assertEqual(status, 409)
                status, _ = reopened.request("POST", "/correction-pairs/F/play",
                                             {"request_id": "play-f", "terminal_id": "hall-a"})
                self.assertEqual(status, 409)
                view = reopened.call("GET", "/correction-pairs/F")
                self.assertEqual(view["stage"], "withdrawn")
                # 已办公告/补讲原执固定可复领。
                self.assertEqual(
                    reopened.call("POST", "/correction-pairs/E/publish",
                                  {"request_id": "pub-e"}),
                    announcement,
                )
                self.assertEqual(
                    reopened.call("POST", "/correction-pairs/E/play",
                                  {"request_id": "play-e", "terminal_id": "hall-a"}),
                    correction,
                )


@contextmanager
def _local(runtime):
    with local_server(runtime) as client:
        yield client


if __name__ == "__main__":
    unittest.main()

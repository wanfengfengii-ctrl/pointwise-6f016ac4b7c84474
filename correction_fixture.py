"""Fault controls for HTTP requests against an in-process museum test server."""
import os
import sqlite3
import unittest
from contextlib import contextmanager
from http.client import RemoteDisconnected
from pathlib import Path
from threading import Event, Lock
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from sessions.http import MuseumRequestHandler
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


if __name__ == "__main__":
    unittest.main()

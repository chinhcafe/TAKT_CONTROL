"""Opening the window while an older copy still runs: ask first, never start a second one silently."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tactmon import launcher


class FakeApp(BaseHTTPRequestHandler):
    state: dict = {"shift": None, "recovery": None}

    def do_GET(self):  # noqa: N802
        if self.path == "/api/v1/config":
            body = {"station_id": "x"}
        elif self.path == "/api/v1/state":
            body = FakeApp.state
        else:
            self.send_error(404)
            return
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def running_app():
    FakeApp.state = {"shift": None, "recovery": None}  # every test starts with an idle copy
    server = HTTPServer(("127.0.0.1", 0), FakeApp)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()


def test_nothing_on_the_port_means_start():
    import socket

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    assert launcher.probe_instance("127.0.0.1", port, timeout=0.3) is None
    assert launcher.may_start("127.0.0.1", port, ask=lambda i: pytest.fail("nobody to ask")) is True


def test_a_running_copy_is_detected_with_its_shift_state(running_app):
    FakeApp.state = {"shift": None, "recovery": None}
    assert launcher.probe_instance("127.0.0.1", running_app) == {"shift_open": False}
    FakeApp.state = {"shift": {"shift_id": "s1"}, "recovery": None}
    assert launcher.probe_instance("127.0.0.1", running_app) == {"shift_open": True}
    FakeApp.state = {"shift": None, "recovery": {"shift_id": "s1"}}  # waiting for resume counts as a shift
    assert launcher.probe_instance("127.0.0.1", running_app) == {"shift_open": True}


def test_something_else_on_the_port_is_not_asked_about():
    server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)  # answers every GET with 501, not our JSON
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert launcher.probe_instance("127.0.0.1", server.server_address[1], timeout=0.5) is None
    finally:
        server.shutdown()


def test_the_answer_decides(running_app):
    stopped = []
    seen = []

    def ask(info):
        seen.append(info)
        return answer

    kwargs = dict(ask=ask, stop=lambda port: stopped.append(port) or True)
    answer = False
    assert launcher.may_start("127.0.0.1", running_app, **kwargs) is False and stopped == []  # kept: nothing is closed
    answer = True
    assert launcher.may_start("127.0.0.1", running_app, **kwargs) is True and stopped == [running_app]
    assert seen[0] == {"shift_open": False}


def test_if_the_old_copy_cannot_be_closed_the_new_one_does_not_start(running_app):
    assert launcher.may_start("127.0.0.1", running_app, ask=lambda i: True, stop=lambda port: False) is False


def test_without_anyone_to_ask_the_running_copy_is_kept(monkeypatch):
    monkeypatch.setattr(launcher.os, "name", "posix")
    monkeypatch.setattr(launcher.shutil, "which", lambda name: None)
    monkeypatch.setattr(launcher.sys, "stdin", None)
    assert launcher.ask_replace({"shift_open": False}) is False

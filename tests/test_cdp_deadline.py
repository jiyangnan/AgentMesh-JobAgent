"""Actual local WebSocket frames verify the public CDP timeout contract."""
import json
import math
import socket
import threading
import time

import pytest
import websocket

from jobagent.drivers.boss.cdp_client import CDPClient


def client_pair():
    local, remote = socket.socketpair()
    ws = websocket.WebSocket()
    ws.sock, ws.connected = local, True
    ws.settimeout(0.5)
    client = CDPClient()
    client.ws = ws
    return client, remote


def send_frame(peer, value):
    frame = websocket.ABNF.create_frame(json.dumps(value), websocket.ABNF.OPCODE_TEXT)
    frame.mask_value = 0
    peer.sendall(frame.format())


@pytest.mark.parametrize("events", [False, True])
def test_quiet_socket_and_irrelevant_events_respect_short_command_deadline(events):
    client, peer = client_pair()
    stopped = threading.Event()

    def noise():
        for _ in range(3):
            if stopped.wait(0.02):
                break
            send_frame(peer, {"method": "Page.frameNavigated"})

    thread = threading.Thread(target=noise) if events else None
    if thread:
        thread.start()
    try:
        started = time.monotonic()
        with pytest.raises(RuntimeError, match="超时"):
            client.evaluate("location.href", timeout=0.08, strict_deadline=True)
        elapsed = time.monotonic() - started
        assert 0.06 <= elapsed < 0.25
        assert client.ws.gettimeout() == 0.5
    finally:
        stopped.set()
        if thread:
            thread.join(timeout=1)
        peer.close()
        client.disconnect()


def test_matching_response_after_event_restores_socket_timeout():
    client, peer = client_pair()
    try:
        send_frame(peer, {"method": "Page.loadEventFired"})
        send_frame(peer, {"id": 1, "result": {"result": {"value": "ok"}}})
        assert client.evaluate("'ok'", timeout=0.1, strict_deadline=True)["result"]["value"] == "ok"
        assert client.ws.gettimeout() == 0.5
    finally:
        peer.close()
        client.disconnect()


def test_default_path_preserves_existing_wait_semantics():
    client, peer = client_pair()
    try:
        started = time.monotonic()
        with pytest.raises(RuntimeError, match="超时"):
            client.evaluate("location.href", timeout=0.08)
        assert time.monotonic() - started >= 0.4
        assert client.ws.gettimeout() == 0.5
    finally:
        peer.close()
        client.disconnect()


def test_late_response_after_timeout_cannot_answer_next_request():
    client, peer = client_pair()
    try:
        with pytest.raises(RuntimeError, match="超时"):
            client.evaluate("'first'", timeout=0.02, strict_deadline=True)
        send_frame(peer, {"id": 1, "result": {"result": {"value": "late"}}})
        send_frame(peer, {"id": 2, "result": {"result": {"value": "second"}}})
        assert client.evaluate("'second'", timeout=0.1, strict_deadline=True)["result"]["value"] == "second"
    finally:
        peer.close()
        client.disconnect()


def test_slow_partial_frame_cannot_extend_deadline_and_remains_decodable():
    client, peer = client_pair()
    stopped = threading.Event()
    frame = websocket.ABNF.create_frame(json.dumps({"id": 1, "result": {"value": "x" * 5000}}),
                                        websocket.ABNF.OPCODE_TEXT)
    frame.mask_value = 0
    payload = frame.format()

    def trickle():
        for offset in range(0, len(payload), 500):
            if stopped.wait(0.02):
                return
            peer.sendall(payload[offset:offset+500])

    thread = threading.Thread(target=trickle)
    thread.start()
    try:
        started = time.monotonic()
        with pytest.raises(RuntimeError, match="超时"):
            client.send("Runtime.evaluate", timeout=0.07, strict_deadline=True)
        assert time.monotonic() - started < 0.18
        thread.join(timeout=1)
        send_frame(peer, {"id": 2, "result": {"value": "next"}})
        assert client.send("Runtime.evaluate", timeout=0.1, strict_deadline=True) == {"value": "next"}
        assert client.ws.gettimeout() == 0.5
    finally:
        stopped.set()
        thread.join(timeout=1)
        peer.close()
        client.disconnect()


@pytest.mark.parametrize("bad", [{"id": 1, "error": {"message": "fixture"}}, "malformed"])
def test_protocol_failure_restores_original_socket_timeout(bad):
    client, peer = client_pair()
    try:
        send_frame(peer, bad)
        with pytest.raises(RuntimeError):
            client.send("Page.navigate", {"url": "https://example.invalid"}, timeout=0.1, strict_deadline=True)
        assert client.ws.gettimeout() == 0.5
    finally:
        peer.close()
        client.disconnect()


@pytest.mark.parametrize("timeout", [0, -1, math.inf, math.nan])
def test_invalid_timeout_sends_no_command(timeout):
    client, peer = client_pair()
    try:
        peer.settimeout(0.02)
        with pytest.raises(ValueError):
            client.send("Runtime.evaluate", timeout=timeout, strict_deadline=True)
        with pytest.raises(TimeoutError):
            peer.recv(1)
        assert client.ws.gettimeout() == 0.5
    finally:
        peer.close()
        client.disconnect()


def test_send_and_receive_share_one_budget_and_restore_on_send_failure():
    class Socket:
        connected = True
        sock = object()
        timeout = 10
        def gettimeout(self): return self.timeout
        def settimeout(self, value): self.timeout = value
        def send(self, _):
            assert self.timeout <= 0.1
            time.sleep(0.04)
        def recv(self):
            assert self.timeout < 0.08
            raise websocket.WebSocketTimeoutException()

    client = CDPClient()
    client.ws = Socket()
    with pytest.raises(RuntimeError, match="超时"):
        client.send("Runtime.evaluate", timeout=0.1, strict_deadline=True)
    assert client.ws.timeout == 10

    def fail(_): raise OSError("synthetic send failure")
    client.ws.send = fail
    with pytest.raises((RuntimeError, OSError)):
        client.send("Runtime.evaluate", timeout=0.1, strict_deadline=True)
    assert client.ws.timeout == 10

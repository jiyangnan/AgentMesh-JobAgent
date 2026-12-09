"""CDP WebSocket client — thin wrapper over Chrome DevTools Protocol."""

from __future__ import annotations

import json
import math
import time
from typing import Any

import websocket


class _DeadlineSocket:
    """Bound each socket chunk, including partial WebSocket frames and pings."""

    def __init__(self, sock, deadline):
        self._socket, self._deadline = sock, deadline

    def __getattr__(self, name):
        return getattr(self._socket, name)

    def gettimeout(self):
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise websocket.WebSocketTimeoutException("CDP deadline reached")
        return remaining

    def recv(self, *args, **kwargs):
        self._socket.settimeout(self.gettimeout())
        return self._socket.recv(*args, **kwargs)

    def send(self, *args, **kwargs):
        self._socket.settimeout(self.gettimeout())
        return self._socket.send(*args, **kwargs)


class CDPClient:
    """WebSocket client for Chrome DevTools Protocol.

    Maps CDP method calls to request/response pairs with auto-incrementing IDs.
    """

    def __init__(self):
        self.ws: websocket.WebSocket | None = None
        self.ws_url = ""
        self._id_counter = 0
        self._pending: dict[int, Any] = {}  # id -> (resolve, reject)  — simplified inline

    def connect(self, ws_url: str, timeout: float = 10.0) -> None:
        """Open WebSocket connection to a CDP endpoint."""
        self.disconnect()
        self.ws = websocket.create_connection(ws_url, timeout=timeout, suppress_origin=True)
        self.ws_url = ws_url

    def disconnect(self) -> None:
        if self.ws:
            try:
                self.ws.close()
            except Exception:  # noqa: BLE001, S110 - Preserve legacy best-effort disconnect.
                pass
            self.ws = None
        self.ws_url = ""
        self._pending.clear()

    @property
    def connected(self) -> bool:
        return self.ws is not None and self.ws.connected

    def send(self, method: str, params: dict[str, Any] | None = None, timeout: float = 30.0,
             *, strict_deadline: bool = False) -> Any:
        """Send a CDP method call and wait for the response.

        Args:
            method: CDP method name, e.g. 'Runtime.evaluate'.
            params: Method parameters dict.
            timeout: Seconds to wait for response.

        Returns:
            The parsed JSON result from CDP.

        Raises:
            RuntimeError: If not connected or request times out / errors.
        """
        if not self.connected:
            raise RuntimeError("CDP 未连接")
        if strict_deadline and (not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("A strict CDP deadline must be finite and positive")

        self._id_counter += 1
        msg_id = self._id_counter
        payload = {"id": msg_id, "method": method, "params": params or {}}
        if strict_deadline:
            return self._send_bounded(payload, timeout)

        self.ws.send(json.dumps(payload))
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                raw = self.ws.recv()
                data = json.loads(raw)
                # Only handle responses with matching id
                if data.get("id") == msg_id:
                    if "error" in data:
                        raise RuntimeError(f"CDP error: {data['error']}")
                    return data.get("result")
                # Ignore events (no id or different id)
            except websocket.WebSocketTimeoutException:
                continue
            except Exception as e:  # noqa: BLE001 - Preserve the existing CDP error wrapper.
                raise RuntimeError(f"CDP 通信错误: {e}")
        raise RuntimeError(f"CDP 请求超时: {method}")

    def _send_bounded(self, payload: dict[str, Any], timeout: float) -> Any:
        """Opt-in deadline; existing readers retain their legacy wait semantics."""
        deadline = time.monotonic() + timeout
        previous = self.ws.gettimeout()
        sock = self.ws.sock
        self.ws.sock = _DeadlineSocket(sock, deadline)
        method = payload["method"]
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(f"CDP 请求超时: {method}")
            self.ws.settimeout(remaining)
            self.ws.send(json.dumps(payload))
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self.ws.settimeout(remaining)
                try:
                    data = json.loads(self.ws.recv())
                    if time.monotonic() >= deadline:
                        break
                    if data.get("id") == payload["id"]:
                        if "error" in data:
                            raise RuntimeError(f"CDP error: {data['error']}")
                        return data.get("result")
                except websocket.WebSocketTimeoutException:
                    continue
                except Exception as exc:
                    raise RuntimeError(f"CDP 通信错误: {exc}") from exc
        finally:
            self.ws.sock = sock
            self.ws.settimeout(previous)
        raise RuntimeError(f"CDP 请求超时: {method}")

    def evaluate(self, expression: str, await_promise: bool = False, return_by_value: bool = True,
                 timeout: float = 30.0, *, strict_deadline: bool = False) -> Any:
        """Convenience: Runtime.evaluate with common defaults."""
        result = self.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "awaitPromise": await_promise,
                "returnByValue": return_by_value,
            },
            timeout=timeout,
            **({"strict_deadline": True} if strict_deadline else {}),
        )
        # result is the CDP result dict; caller usually wants result.result.value
        return result

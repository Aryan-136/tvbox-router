"""Minimal stdlib HTTP helpers (injectable for tests)."""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from typing import Any, Protocol

USER_AGENT = "tvbox-router/0.3"


class Http(Protocol):
    def get_bytes(self, url: str, headers: dict[str, str] | None = None) -> bytes: ...
    def request_json(self, method: str, url: str, headers: dict[str, str] | None = None,
                     body: Any = None) -> Any: ...


class UrllibHttp:
    def __init__(self, timeout: float = 60.0) -> None:
        self.timeout = timeout

    def _open(self, req: urllib.request.Request) -> bytes:
        req.add_header("User-Agent", USER_AGENT)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 (https only)
            return resp.read()

    def get_bytes(self, url: str, headers: dict[str, str] | None = None) -> bytes:
        if not url.startswith("https://"):
            raise ValueError("only https URLs are allowed")
        return self._open(urllib.request.Request(url, headers=headers or {}))  # noqa: S310 (https checked)

    def request_json(self, method: str, url: str, headers: dict[str, str] | None = None,
                     body: Any = None) -> Any:
        if not url.startswith("https://"):
            raise ValueError("only https URLs are allowed")
        data = None
        hdrs = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)  # noqa: S310 (https checked)
        raw = self._open(req)
        return json.loads(raw) if raw.strip() else None


HttpFactory = Callable[[], Http]

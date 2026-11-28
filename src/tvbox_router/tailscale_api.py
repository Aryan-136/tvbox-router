"""Tailscale admin API: approve subnet routes, disable key expiry, overlap checks.

The API key is read from the ``TS_API_KEY`` environment variable only, so it
never lands in shell history or command-line process listings.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from .device import subnets_overlap
from .http import Http

API = "https://api.tailscale.com/api/v2"


class ApiKeyMissing(RuntimeError):
    pass


def api_key_from_env() -> str:
    key = os.environ.get("TS_API_KEY", "").strip()
    if not key:
        raise ApiKeyMissing("set TS_API_KEY to a Tailscale API access token (revoke it after use)")
    return key


@dataclass(frozen=True)
class Overlap:
    device: str
    route: str
    conflicts_with: str


class TailscaleAPI:
    def __init__(self, http: Http, api_key: str, tailnet: str = "-") -> None:
        if not api_key:
            raise ApiKeyMissing("empty API key")
        self.http = http
        self.tailnet = tailnet
        self._headers = {"Authorization": f"Bearer {api_key}"}

    def _req(self, method: str, path: str, body: Any = None) -> Any:
        return self.http.request_json(method, API + path, self._headers, body)

    def devices(self) -> list[dict[str, Any]]:
        return list(self._req("GET", f"/tailnet/{self.tailnet}/devices")["devices"])

    def find_device(self, hostname: str) -> dict[str, Any]:
        matches = [d for d in self.devices()
                   if d.get("hostname") == hostname or str(d.get("name", "")).split(".")[0] == hostname]
        if len(matches) != 1:
            raise LookupError(f"expected exactly one device named {hostname!r}, found {len(matches)}")
        return matches[0]

    def routes(self, device_id: str) -> dict[str, list[str]]:
        r = self._req("GET", f"/device/{device_id}/routes")
        return {"advertised": r.get("advertisedRoutes") or [], "enabled": r.get("enabledRoutes") or []}

    def enable_routes(self, device_id: str, routes: list[str]) -> list[str]:
        r = self._req("POST", f"/device/{device_id}/routes", {"routes": routes})
        return list(r.get("enabledRoutes") or [])

    def disable_key_expiry(self, device_id: str) -> bool:
        self._req("POST", f"/device/{device_id}/key", {"keyExpiryDisabled": True})
        return bool(self._req("GET", f"/device/{device_id}").get("keyExpiryDisabled"))

    def overlaps(self, device_id: str, new_routes: list[str]) -> list[Overlap]:
        """Routes other devices advertise that collide with `new_routes`."""
        found: list[Overlap] = []
        for d in self.devices():
            if d["id"] == device_id:
                continue
            for r in self.routes(d["id"])["advertised"]:
                if r in ("0.0.0.0/0", "::/0"):  # exit nodes are not LAN overlaps
                    continue
                for n in new_routes:
                    if subnets_overlap(r, n):
                        found.append(Overlap(d.get("hostname", d["id"]), r, n))
        return found

    def approve(self, hostname: str, routes: list[str] | None = None) -> dict[str, Any]:
        """Enable advertised (or given) routes and disable key expiry."""
        dev = self.find_device(hostname)
        current = self.routes(dev["id"])
        wanted = routes or current["advertised"]
        missing = [r for r in wanted if r not in current["advertised"]]
        if missing:
            raise ValueError(f"device does not advertise {missing}; add them in the app first")
        return {
            "device": dev.get("name"),
            "overlaps": [o.__dict__ for o in self.overlaps(dev["id"], wanted)],
            "enabled_routes": self.enable_routes(dev["id"], sorted(set(current["enabled"]) | set(wanted))),
            "key_expiry_disabled": self.disable_key_expiry(dev["id"]),
        }

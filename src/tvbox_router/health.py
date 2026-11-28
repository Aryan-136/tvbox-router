"""One-shot health check for a deployed box."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from . import tailscale
from .adb import Adb
from .device import parse_lan_subnets, parse_meminfo, parse_tailscale_ip

MIN_FREE_MB = 150


@dataclass
class Health:
    reachable: bool
    uptime_s: float | None = None
    mem_available_mb: int | None = None
    tailscale_installed: bool = False
    tailscale_ip: str | None = None
    always_on_vpn: bool = False
    adb_auth: bool = False
    lan_subnets: list[str] | None = None
    problems: list[str] | None = None

    @property
    def ok(self) -> bool:
        return self.reachable and not self.problems

    def as_dict(self) -> dict[str, object]:
        d = asdict(self)
        d["ok"] = self.ok
        return d


def check(adb: Adb) -> Health:
    try:
        adb.connect()
        if adb.state() != "device":
            return Health(reachable=False, problems=["device not in 'device' state (unauthorized?)"])
    except Exception as exc:  # noqa: BLE001 - report any transport failure as unreachable
        return Health(reachable=False, problems=[str(exc)])

    h = Health(reachable=True, problems=[])
    h.uptime_s = float(adb.shell("cat /proc/uptime").split()[0])
    mem = parse_meminfo(adb.shell("cat /proc/meminfo"))
    h.mem_available_mb = mem.get("MemAvailable", mem.get("MemFree"))
    h.tailscale_installed = tailscale.is_installed(adb)
    h.tailscale_ip = parse_tailscale_ip(adb.shell("ip -o addr", check=False))
    h.always_on_vpn = adb.shell("settings get secure always_on_vpn_app").strip() == tailscale.PKG
    h.adb_auth = adb.getprop("ro.adb.secure") == "1"
    h.lan_subnets = parse_lan_subnets(adb.shell("ip route", check=False))

    assert h.problems is not None
    if not h.tailscale_installed:
        h.problems.append("Tailscale app not installed")
    elif not h.tailscale_ip:
        h.problems.append("Tailscale VPN is not up (no 100.x address)")
    if not h.always_on_vpn:
        h.problems.append("Tailscale is not the always-on VPN (won't start after reboot)")
    if not h.adb_auth:
        h.problems.append("adb accepts unauthenticated connections (run lock-adb)")
    if h.mem_available_mb is not None and h.mem_available_mb < MIN_FREE_MB:
        h.problems.append(f"low memory: {h.mem_available_mb} MB available")
    if not h.lan_subnets:
        h.problems.append("no LAN subnet detected (cable/Wi-Fi down?)")
    return h

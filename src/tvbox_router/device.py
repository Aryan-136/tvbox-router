"""Device inspection and pure parsers for adb output."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import asdict, dataclass

from .adb import Adb

PROPS = {
    "model": "ro.product.model",
    "android": "ro.build.version.release",
    "sdk": "ro.build.version.sdk",
    "soc": "ro.hardware",
    "abi": "ro.product.cpu.abilist",
    "build_type": "ro.build.type",
    "adb_secure": "ro.adb.secure",
}


@dataclass
class DeviceInfo:
    model: str
    android: str
    sdk: str
    soc: str
    abi: str
    build_type: str
    adb_secure: bool
    root: bool
    mem_total_mb: int
    mem_available_mb: int
    lan_subnets: list[str]
    tailscale_ip: str | None

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def parse_meminfo(text: str) -> dict[str, int]:
    """Return values from /proc/meminfo in MB (keys as in the file)."""
    out: dict[str, int] = {}
    for line in text.splitlines():
        m = re.match(r"^(\w+):\s+(\d+)\s*kB", line.strip())
        if m:
            out[m.group(1)] = int(m.group(2)) // 1024
    return out


def parse_lan_subnets(ip_route: str) -> list[str]:
    """Extract directly-connected private IPv4 subnets from `ip route` output.

    Ignores VPN/tunnel interfaces (tun*, tailscale*) and the CGNAT range
    Tailscale uses, so only the physical LAN is reported.
    """
    subnets: list[str] = []
    for line in ip_route.splitlines():
        m = re.match(r"^(\d+\.\d+\.\d+\.\d+/\d+)\s+dev\s+(\S+).*scope link", line.strip())
        if not m:
            continue
        net_s, dev = m.groups()
        if dev.startswith(("tun", "tailscale", "lo")):
            continue
        net = ipaddress.ip_network(net_s, strict=False)
        if net.is_private and not net.subnet_of(ipaddress.ip_network("100.64.0.0/10")):
            if str(net) not in subnets:
                subnets.append(str(net))
    return subnets


def parse_tailscale_ip(ip_addr: str) -> str | None:
    """Find the Tailscale 100.64.0.0/10 address on a tun interface."""
    cgnat = ipaddress.ip_network("100.64.0.0/10")
    for m in re.finditer(r"inet (\d+\.\d+\.\d+\.\d+)/\d+", ip_addr):
        ip = ipaddress.ip_address(m.group(1))
        if ip in cgnat:
            return str(ip)
    return None


def subnets_overlap(a: str, b: str) -> bool:
    return ipaddress.ip_network(a, strict=False).overlaps(ipaddress.ip_network(b, strict=False))


def inspect(adb: Adb) -> DeviceInfo:
    props = {k: adb.getprop(v) for k, v in PROPS.items()}
    mem = parse_meminfo(adb.shell("cat /proc/meminfo"))
    routes = adb.shell("ip route", check=False)
    addrs = adb.shell("ip -o addr", check=False)
    return DeviceInfo(
        model=props["model"],
        android=props["android"],
        sdk=props["sdk"],
        soc=props["soc"],
        abi=props["abi"],
        build_type=props["build_type"],
        adb_secure=props["adb_secure"] == "1",
        root=adb.has_root(),
        mem_total_mb=mem.get("MemTotal", 0),
        mem_available_mb=mem.get("MemAvailable", mem.get("MemFree", 0)),
        lan_subnets=parse_lan_subnets(routes),
        tailscale_ip=parse_tailscale_ip(addrs),
    )

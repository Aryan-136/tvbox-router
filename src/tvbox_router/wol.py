"""Wake-on-LAN: locally by broadcast, or remotely through the box.

Broadcasts don't cross routers or Tailscale. To wake a PC in another office,
the box (on that LAN) temporarily pins the target's MAC in its neighbour table
(root), so a *unicast* magic packet sent from this PC through the Tailscale
subnet route reaches the sleeping NIC (a sleeping PC can't answer ARP). The pin
is removed afterwards so a future DHCP reassignment of that IP isn't broken.

Sending from the box itself isn't used: stock Android toybox `nc` (0.7.x) has
no UDP support.
"""

from __future__ import annotations

import ipaddress
import json
import re
import shlex
import socket
import time
from pathlib import Path

from .adb import Adb

MAC_RE = re.compile(r"^[0-9a-f]{12}$")


class WolError(RuntimeError):
    pass


def parse_mac(mac: str) -> str:
    clean = re.sub(r"[^0-9a-fA-F]", "", mac).lower()
    if not MAC_RE.match(clean):
        raise WolError(f"invalid MAC address: {mac!r}")
    return ":".join(clean[i:i + 2] for i in range(0, 12, 2))


def magic_packet(mac: str) -> bytes:
    return b"\xff" * 6 + bytes.fromhex(parse_mac(mac).replace(":", "")) * 16


def send_local(mac: str, *, broadcast: str = "255.255.255.255", ip: str | None = None,
               port: int = 9) -> list[str]:
    """Send from this PC: broadcast (same LAN) and unicast to `ip` if given."""
    pkt = magic_packet(mac)
    sent: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for dest in filter(None, (broadcast, ip)):
            try:
                s.sendto(pkt, (dest, port))
                sent.append(f"{dest}:{port}")
            except OSError:
                continue
    return sent


def subnet_broadcast(ip: str, prefix: int = 24) -> str:
    return str(ipaddress.ip_network(f"{ip}/{prefix}", strict=False).broadcast_address)


def build_pin_script(mac: str, ip: str, iface: str) -> str:
    """Root script: make the box resolve `ip` to `mac` even though the PC is asleep."""
    ipaddress.ip_address(ip)  # validate before it reaches a root shell
    return (f"ip neigh replace {ip} lladdr {parse_mac(mac)} dev {shlex.quote(iface)} nud permanent\n"
            f"ip neigh show {ip}")


def build_unpin_script(ip: str, iface: str) -> str:
    ipaddress.ip_address(ip)
    return f"ip neigh del {ip} dev {shlex.quote(iface)} 2>/dev/null; echo UNPINNED"


def box_iface_for(adb: Adb, ip: str) -> str:
    out = adb.shell(f"ip route get {ip}", check=False)
    m = re.search(r"\bdev (\S+)", out)
    if not m:
        raise WolError(f"box has no route to {ip}")
    return m.group(1)


def send_via_box(adb: Adb, mac: str, ip: str, port: int = 9, *, repeats: int = 3,
                 gap_s: float = 0.3) -> dict[str, object]:
    if not adb.has_root():
        raise WolError("remote wake needs root on the box (to pin the MAC); use --via local on the LAN")
    iface = box_iface_for(adb, ip)
    out = adb.run_root_script(build_pin_script(mac, ip, iface), check=False)
    pinned = parse_mac(mac) in out.lower()
    if not pinned:
        raise WolError(f"could not pin {mac} for {ip} on the box: {out.strip()}")
    sent: list[str] = []
    try:
        for _ in range(repeats):  # UDP is lossy; magic packets are idempotent
            sent += send_local(mac, broadcast="", ip=ip, port=port)
            time.sleep(gap_s)
    finally:
        unpinned = "UNPINNED" in adb.run_root_script(build_unpin_script(ip, iface), check=False)
    return {"iface": iface, "mac_pinned_on_box": pinned, "sent_from_pc": sent, "unpinned": unpinned}


def resolve(target: str, inventory: Path | None) -> tuple[str, str | None]:
    """`target` may be a MAC, an IP or a hostname; look up the rest in a scan report."""
    try:
        return parse_mac(target), None
    except WolError:
        pass
    if not inventory or not inventory.is_file():
        raise WolError(f"no MAC for {target!r}: run `discover` first or pass --mac")
    data = json.loads(inventory.read_text(encoding="utf-8"))
    for h in data.get("hosts", []):
        if target in (h.get("ip"), h.get("hostname")) and h.get("mac"):
            return parse_mac(h["mac"]), h["ip"]
    raise WolError(f"{target!r} not found with a MAC in {inventory}; pass --mac")

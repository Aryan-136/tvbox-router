"""One-command discovery: gather every reachable subnet, scan it, build a report."""

from __future__ import annotations

import asyncio
import ipaddress
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import netscan
from .adb import Adb, AdbError
from .device import parse_lan_subnets
from .netscan import Host, ScanOptions, Target


@dataclass
class DiscoveryResult:
    started: str
    finished: str
    targets: list[Target]
    skipped: list[Target]
    hosts: list[Host]
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "started": self.started, "finished": self.finished,
            "targets": [t.__dict__ for t in self.targets],
            "skipped": [t.__dict__ for t in self.skipped],
            "hosts": [netscan.host_to_dict(h) for h in self.hosts],
            "notes": self.notes,
            "summary": summarize(self.hosts),
        }


def summarize(hosts: list[Host]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for h in hosts:
        for label in h.labels or [h.kind]:
            counts[label] = counts.get(label, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def box_sweep_script(subnet: str) -> str:
    """Shell for the box: ping every host in a /24-or-smaller subnet in parallel."""
    net = ipaddress.ip_network(subnet)
    ips = " ".join(str(i) for i in net.hosts())
    return f"for i in {ips}; do ping -c 1 -W 1 $i >/dev/null 2>&1 & done; wait; cat /proc/net/arp"


def box_targets_and_macs(adb: Adb, notes: list[str]) -> tuple[list[Target], dict[str, str]]:
    """LAN subnets the box is on + MACs it learns by pinging them (fills its ARP table)."""
    try:
        adb.connect()
        subnets = parse_lan_subnets(adb.shell("ip route", check=False))
    except AdbError as exc:
        notes.append(f"box not reachable, skipped box data: {exc}")
        return [], {}
    macs: dict[str, str] = {}
    for s in subnets:
        if ipaddress.ip_network(s).num_addresses > 256:
            notes.append(f"box sweep skipped for {s} (larger than /24)")
            continue
        macs.update(netscan.parse_arp(adb.shell(box_sweep_script(s), check=False, timeout=180)))
    return [Target(s, [f"box:{adb.serial}"]) for s in subnets], macs


def discover(*, adb: Adb | None, extra: list[str], use_local: bool, use_tailscale: bool,
             opts: ScanOptions, max_hosts: int,
             progress: Callable[[str], None] | None = None,
             local_subnets: Callable[[], list[str]] = netscan.local_subnets,
             local_arp: Callable[[], dict[str, str]] = netscan.local_arp,
             tailscale_routes: Callable[[], list[Target]] = netscan.tailscale_routes) -> DiscoveryResult:
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    notes: list[str] = []
    groups: list[list[Target]] = []
    macs: dict[str, str] = {}

    for cidr in extra:
        groups.append([Target(str(ipaddress.ip_network(cidr, strict=False)), ["manual"])])
    if adb is not None:
        t, m = box_targets_and_macs(adb, notes)
        groups.append(t)
        macs.update(m)
    if use_local:
        groups.append([Target(s, ["this-pc"]) for s in local_subnets()])
    if use_tailscale:
        groups.append(tailscale_routes())

    targets, skipped = netscan.split_by_size(netscan.merge_targets(groups), max_hosts)
    for t in skipped:
        notes.append(f"skipped {t.subnet}: more than {max_hosts} hosts (raise --max-hosts or use --target)")
    if not targets:
        notes.append("no subnets to scan: give --target CIDR, --serial, or join a LAN/tailnet")

    if use_local:
        macs = {**local_arp(), **macs}
    hosts = asyncio.run(netscan.scan_targets(targets, opts, macs, progress))
    hosts.sort(key=lambda h: (ipaddress.ip_network(h.subnet), ipaddress.ip_address(h.ip)))
    finished = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return DiscoveryResult(started, finished, targets, skipped, hosts, notes)

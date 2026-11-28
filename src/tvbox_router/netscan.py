"""Network discovery: find subnets, sweep hosts, probe ports, classify devices.

Everything here is pure Python (asyncio sockets) so it works from any PC that can
route to the target subnets — directly on the LAN, or remotely through a
Tailscale subnet router.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import platform
import re
import shutil
import socket
import ssl
import subprocess
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field

# port -> service label
PORTS: dict[int, str] = {
    21: "FTP", 22: "SSH", 23: "Telnet", 53: "DNS", 80: "HTTP", 81: "HTTP-alt",
    135: "MS-RPC", 139: "NetBIOS", 443: "HTTPS", 445: "SMB", 515: "LPD", 548: "AFP",
    554: "RTSP", 631: "IPP", 1433: "MSSQL", 1883: "MQTT", 2049: "NFS", 3306: "MySQL",
    3389: "RDP", 5000: "Synology/UPnP", 5001: "Synology-HTTPS", 5432: "PostgreSQL",
    5555: "ADB", 5900: "VNC", 8000: "HTTP-8000", 8080: "HTTP-8080", 8291: "MikroTik",
    8443: "HTTPS-8443", 9100: "JetDirect", 34567: "DVR(XMeye)", 37777: "Dahua",
}
HTTP_PORTS = (80, 81, 8000, 8080)
HTTPS_PORTS = (443, 8443, 5001)
BANNER_PORTS = (21, 22, 23)
CGNAT = ipaddress.ip_network("100.64.0.0/10")
VIRTUAL_ADAPTER_RE = re.compile(r"vEthernet|VirtualBox|VMware|WSL|Hyper-V|Docker|Loopback|Tailscale|"
                                r"ZeroTier|Npcap|Bluetooth|docker|veth|br-|virbr|tun|tap", re.I)


# -- data ------------------------------------------------------------------
@dataclass
class Target:
    subnet: str
    sources: list[str]


@dataclass
class Host:
    ip: str
    subnet: str
    alive_by: list[str] = field(default_factory=list)  # ping / tcp / arp
    open_ports: list[int] = field(default_factory=list)
    services: list[str] = field(default_factory=list)
    banners: dict[str, str] = field(default_factory=dict)
    mac: str | None = None
    hostname: str | None = None
    kind: str = "Unknown"
    labels: list[str] = field(default_factory=list)


# -- subnet discovery (pure parsers + thin collectors) ----------------------
def _usable(net: ipaddress.IPv4Network) -> bool:
    return (net.is_private and not net.is_loopback and not net.is_link_local
            and not net.subnet_of(CGNAT) and net.prefixlen < 32)


def parse_ipconfig(text: str) -> list[str]:
    """Windows `ipconfig` -> private IPv4 subnets of physical adapters."""
    subnets: list[str] = []
    adapter, ip = "", None
    for raw in text.splitlines():
        if raw and not raw.startswith(" ") and raw.rstrip().endswith(":"):
            adapter, ip = raw.strip(), None
            continue
        m = re.search(r"IPv4 Address[ .]*:\s*([\d.]+)", raw)
        if m:
            ip = m.group(1)
            continue
        m = re.search(r"Subnet Mask[ .]*:\s*([\d.]+)", raw)
        if m and ip and not VIRTUAL_ADAPTER_RE.search(adapter):
            net = ipaddress.ip_network(f"{ip}/{m.group(1)}", strict=False)
            if _usable(net) and str(net) not in subnets:
                subnets.append(str(net))
            ip = None
    return subnets


def parse_ip_addr(text: str) -> list[str]:
    """Linux `ip -o -4 addr` / macOS `ifconfig` -> private IPv4 subnets."""
    subnets: list[str] = []
    for line in text.splitlines():
        iface = line.split(":")[1].strip() if line[:1].isdigit() and ":" in line else line.split(" ")[0]
        if VIRTUAL_ADAPTER_RE.search(iface):
            continue
        m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)/(\d+)", line)
        if not m:
            m2 = re.search(r"inet (\d+\.\d+\.\d+\.\d+) netmask 0x([0-9a-f]{8})", line)
            if not m2:
                continue
            prefix = bin(int(m2.group(2), 16)).count("1")
            m_ip, m_pre = m2.group(1), str(prefix)
        else:
            m_ip, m_pre = m.group(1), m.group(2)
        net = ipaddress.ip_network(f"{m_ip}/{m_pre}", strict=False)
        if _usable(net) and str(net) not in subnets:
            subnets.append(str(net))
    return subnets


def parse_tailscale_status(text: str) -> list[Target]:
    """`tailscale status --json` -> approved subnet routes per peer."""
    data = json.loads(text)
    found: list[Target] = []
    nodes = [data.get("Self") or {}, *(data.get("Peer") or {}).values()]
    for node in nodes:
        for route in node.get("PrimaryRoutes") or []:
            net = ipaddress.ip_network(route, strict=False)
            if net.version == 4 and net.prefixlen > 0:
                found.append(Target(str(net), [f"tailscale:{node.get('HostName', '?')}"]))
    return found


def parse_arp(text: str) -> dict[str, str]:
    """Windows `arp -a`, Linux `ip neigh` or /proc/net/arp -> {ip: mac}."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        ip = re.search(r"\b(\d+\.\d+\.\d+\.\d+)\b", line)
        mac = re.search(r"\b([0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5})\b", line)
        if not ip or not mac:
            continue
        m = mac.group(1).lower().replace("-", ":")
        if m in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff") or m.startswith("01:00:5e"):
            continue
        out[ip.group(1)] = m
    return out


def _run(argv: list[str], timeout: float = 15) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace", check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def local_subnets(run: Callable[[list[str]], str] = _run) -> list[str]:
    if platform.system() == "Windows":
        return parse_ipconfig(run(["ipconfig"]))
    if shutil.which("ip"):
        return parse_ip_addr(run(["ip", "-o", "-4", "addr"]))
    return parse_ip_addr(run(["ifconfig"]))


def local_arp(run: Callable[[list[str]], str] = _run) -> dict[str, str]:
    if platform.system() != "Windows" and shutil.which("ip"):
        return parse_arp(run(["ip", "neigh"]))
    return parse_arp(run(["arp", "-a"]))


def tailscale_routes(run: Callable[[list[str]], str] = _run) -> list[Target]:
    exe = shutil.which("tailscale")
    if not exe:
        return []
    out = run([exe, "status", "--json"])
    try:
        return parse_tailscale_status(out) if out.strip() else []
    except (ValueError, KeyError):
        return []


def merge_targets(groups: Iterable[Iterable[Target]]) -> list[Target]:
    merged: dict[str, Target] = {}
    for group in groups:
        for t in group:
            key = str(ipaddress.ip_network(t.subnet, strict=False))
            if key in merged:
                merged[key].sources += [s for s in t.sources if s not in merged[key].sources]
            else:
                merged[key] = Target(key, list(t.sources))
    return list(merged.values())


def split_by_size(targets: list[Target], max_hosts: int) -> tuple[list[Target], list[Target]]:
    ok, skipped = [], []
    for t in targets:
        (ok if ipaddress.ip_network(t.subnet).num_addresses - 2 <= max_hosts else skipped).append(t)
    return ok, skipped


# -- classification --------------------------------------------------------
CCTV_WORDS = ("hikvision", "dahua", "dvr", "nvr", "ipcam", "app-webs", "uniview", "cctv", "camera")
PRINTER_WORDS = ("printer", "laserjet", "officejet", "epson", "canon", "brother", "ricoh",
                 "kyocera", "xerox", "jetdirect")
NAS_WORDS = ("synology", "qnap", "diskstation", "nas", "truenas", "openmediavault")
ROUTER_WORDS = ("router", "mikrotik", "routeros", "tp-link", "openwrt", "gateway", "airtel", "jiofiber",
                "netgear", "d-link", "huawei", "zte", "tenda", "fortigate", "pfsense")


def classify(ip: str, ports: list[int], banners: dict[str, str]) -> tuple[str, list[str]]:
    p = set(ports)
    text = " ".join(banners.values()).lower()
    labels: list[str] = []

    def has(words: tuple[str, ...]) -> bool:
        return any(w in text for w in words)

    if p & {554, 37777, 34567} or has(CCTV_WORDS):
        labels.append("CCTV/DVR")
    if p & {9100, 631, 515} or has(PRINTER_WORDS):
        labels.append("Printer")
    if p & {5000, 5001, 2049, 548} or has(NAS_WORDS):
        labels.append("NAS")
    if 8291 in p or has(ROUTER_WORDS) or (ip.endswith((".1", ".254")) and p & {53, 80, 443}):
        labels.append("Router/Gateway")
    if 3389 in p or {135, 445} <= p:
        labels.append("Windows PC")
    if 445 in p or 139 in p:
        labels.append("File share (SMB)")
    if 21 in p:
        labels.append("FTP server")
    if 5555 in p:
        labels.append("Android (ADB)")
    if 22 in p:
        labels.append("SSH")
    if p & {1433, 3306, 5432}:
        labels.append("Database")
    if 5900 in p:
        labels.append("VNC")
    if not labels and p & {80, 81, 443, 8000, 8080, 8443}:
        labels.append("Web device")
    return (labels[0] if labels else "Unknown"), labels


# -- probing ---------------------------------------------------------------
async def tcp_open(ip: str, port: int, timeout: float) -> bool:
    try:
        _r, w = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    w.close()
    try:
        await w.wait_closed()
    except OSError:
        pass
    return True


def _http_summary(raw: bytes) -> str:
    text = raw.decode("latin-1", "replace")
    server = re.search(r"^Server:\s*(.+?)\r?$", text, re.I | re.M)
    title = re.search(r"<title[^>]*>\s*(.*?)\s*</title>", text, re.I | re.S)
    realm = re.search(r'realm="([^"]+)"', text, re.I)
    parts = [x.group(1).strip()[:80] for x in (server, title, realm) if x]
    return " | ".join(parts)


async def grab_banner(ip: str, port: int, timeout: float) -> str:
    """Best-effort, read-only identification (first line or HTTP Server/title)."""
    tls = None
    if port in HTTPS_PORTS:
        tls = ssl.create_default_context()
        tls.check_hostname = False
        tls.verify_mode = ssl.CERT_NONE  # LAN devices use self-signed certs; nothing sensitive is sent
    try:
        r, w = await asyncio.wait_for(asyncio.open_connection(ip, port, ssl=tls), timeout)
    except (OSError, asyncio.TimeoutError, ssl.SSLError):
        return ""
    try:
        if port in HTTP_PORTS or port in HTTPS_PORTS:
            w.write(f"GET / HTTP/1.0\r\nHost: {ip}\r\nUser-Agent: tvbox-router\r\n\r\n".encode())
            await w.drain()
            data = await asyncio.wait_for(r.read(8192), timeout)
            return _http_summary(data)
        data = await asyncio.wait_for(r.readline(), timeout)
        return data.decode("latin-1", "replace").strip()[:120]
    except (OSError, asyncio.TimeoutError, ssl.SSLError):
        return ""
    finally:
        w.close()


def _ping_argv(ip: str, timeout: float) -> list[str]:
    if platform.system() == "Windows":
        return ["ping", "-n", "1", "-w", str(int(timeout * 1000)), ip]
    return ["ping", "-c", "1", "-W", str(max(1, round(timeout))), ip]


async def ping(ip: str, timeout: float) -> bool:
    try:
        proc = await asyncio.create_subprocess_exec(
            *_ping_argv(ip, timeout), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout + 3)
    except (OSError, asyncio.TimeoutError):
        return False
    # Windows returns 0 for "Destination host unreachable"; require a real reply.
    return b"TTL=" in out.upper() or b"ttl=" in out


async def reverse_dns(ip: str, timeout: float) -> str | None:
    loop = asyncio.get_running_loop()
    try:
        name, *_ = await asyncio.wait_for(loop.run_in_executor(None, socket.gethostbyaddr, ip), timeout)
    except (OSError, asyncio.TimeoutError):
        return None
    return None if name == ip else name


@dataclass
class ScanOptions:
    ports: tuple[int, ...] = tuple(PORTS)
    timeout: float = 0.8
    concurrency: int = 256
    do_ping: bool = True
    do_dns: bool = True
    do_banners: bool = True


async def scan_targets(targets: list[Target], opts: ScanOptions,
                       known_macs: dict[str, str] | None = None,
                       progress: Callable[[str], None] | None = None) -> list[Host]:
    sem = asyncio.Semaphore(opts.concurrency)
    known_macs = known_macs or {}

    async def limited(coro):  # type: ignore[no-untyped-def]
        async with sem:
            return await coro

    hosts: list[Host] = []
    for t in targets:
        net = ipaddress.ip_network(t.subnet)
        ips = [str(i) for i in net.hosts()]
        if progress:
            progress(f"scanning {t.subnet} ({len(ips)} hosts, {len(opts.ports)} ports)")

        pings = await asyncio.gather(*(limited(ping(ip, opts.timeout)) for ip in ips)) \
            if opts.do_ping else [False] * len(ips)
        probes = [(ip, port) for ip in ips for port in opts.ports]
        results = await asyncio.gather(*(limited(tcp_open(ip, port, opts.timeout)) for ip, port in probes))

        open_by_ip: dict[str, list[int]] = {}
        for (ip, port), ok in zip(probes, results, strict=True):
            if ok:
                open_by_ip.setdefault(ip, []).append(port)

        for ip, pinged in zip(ips, pings, strict=True):
            by = (["ping"] if pinged else []) + (["tcp"] if ip in open_by_ip else []) + \
                 (["arp"] if ip in known_macs else [])
            if by:
                ports = sorted(open_by_ip.get(ip, []))
                hosts.append(Host(ip=ip, subnet=t.subnet, alive_by=by, open_ports=ports,
                                  services=[PORTS.get(p, str(p)) for p in ports], mac=known_macs.get(ip)))

    if opts.do_banners:
        jobs = [(h, p) for h in hosts for p in h.open_ports
                if p in HTTP_PORTS or p in HTTPS_PORTS or p in BANNER_PORTS]
        banners = await asyncio.gather(*(limited(grab_banner(h.ip, p, opts.timeout * 2)) for h, p in jobs))
        for (h, p), b in zip(jobs, banners, strict=True):
            if b:
                h.banners[str(p)] = b
    if opts.do_dns:
        names = await asyncio.gather(*(limited(reverse_dns(h.ip, 1.5)) for h in hosts))
        for h, n in zip(hosts, names, strict=True):
            h.hostname = n
    for h in hosts:
        h.kind, h.labels = classify(h.ip, h.open_ports, h.banners)
    return hosts


def host_to_dict(h: Host) -> dict[str, object]:
    return asdict(h)

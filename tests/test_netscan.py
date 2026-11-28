import asyncio
import json

import pytest

from tvbox_router import discovery, netscan, report
from tvbox_router.netscan import ScanOptions, Target

IPCONFIG = """
Windows IP Configuration

Ethernet adapter vEthernet (WSL (Hyper-V firewall)):

   IPv4 Address. . . . . . . . . . . : 172.24.80.1
   Subnet Mask . . . . . . . . . . . : 255.255.240.0

Unknown adapter Tailscale:

   IPv4 Address. . . . . . . . . . . : 100.70.0.9
   Subnet Mask . . . . . . . . . . . : 255.255.255.255

Ethernet adapter Ethernet:

   IPv4 Address. . . . . . . . . . . : 10.10.8.20
   Subnet Mask . . . . . . . . . . . : 255.255.255.0
   Default Gateway . . . . . . . . . : 10.10.8.1

Wireless LAN adapter Wi-Fi:

   IPv4 Address. . . . . . . . . . . : 192.168.1.20
   Subnet Mask . . . . . . . . . . . : 255.255.255.0
"""


def test_parse_ipconfig_skips_virtual_and_tailscale():
    assert netscan.parse_ipconfig(IPCONFIG) == ["10.10.8.0/24", "192.168.1.0/24"]


def test_parse_ip_addr_linux_and_macos():
    linux = ("1: lo    inet 127.0.0.1/8 scope host lo\n"
             "2: eth0    inet 10.0.5.20/24 brd 10.0.5.255 scope global eth0\n"
             "5: docker0    inet 172.17.0.1/16 scope global docker0\n"
             "6: tailscale0    inet 100.64.1.2/32 scope global tailscale0\n")
    assert netscan.parse_ip_addr(linux) == ["10.0.5.0/24"]
    mac = "en0: flags=8863\n\tinet 192.168.50.7 netmask 0xffffff00 broadcast 192.168.50.255\n"
    assert netscan.parse_ip_addr(mac) == ["192.168.50.0/24"]


def test_parse_tailscale_status_routes():
    data = {"Self": {"HostName": "pc", "PrimaryRoutes": None},
            "Peer": {"a": {"HostName": "tx6-mini", "PrimaryRoutes": ["192.168.1.0/24"]},
                     "b": {"HostName": "mumbai-box", "PrimaryRoutes": ["10.10.8.0/24", "0.0.0.0/0", "fd00::/64"]}}}
    got = netscan.parse_tailscale_status(json.dumps(data))
    assert [(t.subnet, t.sources) for t in got] == [
        ("192.168.1.0/24", ["tailscale:tx6-mini"]), ("10.10.8.0/24", ["tailscale:mumbai-box"])]


def test_parse_arp_formats():
    win = "  192.168.1.1           aa-bb-cc-dd-ee-01     dynamic\n  192.168.1.255  ff-ff-ff-ff-ff-ff  static\n"
    assert netscan.parse_arp(win) == {"192.168.1.1": "aa:bb:cc:dd:ee:01"}
    linux = "10.0.0.9 dev eth0 lladdr 11:22:33:44:55:66 REACHABLE\n224.0.0.22 lladdr 01:00:5e:00:00:16\n"
    assert netscan.parse_arp(linux) == {"10.0.0.9": "11:22:33:44:55:66"}


def test_merge_and_size_guard():
    merged = netscan.merge_targets([
        [Target("192.168.1.0/24", ["box"])],
        [Target("192.168.1.7/24", ["this-pc"]), Target("10.0.0.0/16", ["manual"])],
    ])
    assert [(t.subnet, t.sources) for t in merged] == [
        ("192.168.1.0/24", ["box", "this-pc"]), ("10.0.0.0/16", ["manual"])]
    ok, skipped = netscan.split_by_size(merged, 1024)
    assert [t.subnet for t in ok] == ["192.168.1.0/24"]
    assert [t.subnet for t in skipped] == ["10.0.0.0/16"]


@pytest.mark.parametrize("ip,ports,banners,kind", [
    ("192.168.1.30", [80, 554, 8000], {}, "CCTV/DVR"),
    ("192.168.1.31", [80], {"80": "App-webs/ | Hikvision"}, "CCTV/DVR"),
    ("192.168.1.32", [80, 9100, 631], {}, "Printer"),
    ("192.168.1.33", [445, 5000, 5001], {}, "NAS"),
    ("192.168.1.1", [53, 80], {}, "Router/Gateway"),
    ("192.168.1.40", [135, 139, 445, 3389], {}, "Windows PC"),
    ("192.168.1.41", [21], {"21": "220 FileZilla Server"}, "FTP server"),
    ("192.168.1.42", [5555], {}, "Android (ADB)"),
    ("192.168.1.43", [8080], {}, "Web device"),
    ("192.168.1.44", [], {}, "Unknown"),
])
def test_classify(ip, ports, banners, kind):
    assert netscan.classify(ip, ports, banners)[0] == kind


def test_windows_pc_with_shares_gets_both_labels():
    _, labels = netscan.classify("192.168.1.244", [135, 445, 3389], {})
    assert labels[:2] == ["Windows PC", "File share (SMB)"]


def test_http_summary():
    raw = (b"HTTP/1.1 200 OK\r\nServer: nginx\r\nWWW-Authenticate: Basic realm=\"TP-LINK Router\"\r\n\r\n"
           b"<html><title> Synology DiskStation </title>")
    assert netscan._http_summary(raw) == "nginx | Synology DiskStation | TP-LINK Router"


# -- real sockets on localhost ----------------------------------------------
async def _serve(handler):
    srv = await asyncio.start_server(handler, "127.0.0.1", 0)
    return srv, srv.sockets[0].getsockname()[1]


def test_scan_real_sockets_with_banners(monkeypatch):
    async def main():
        async def ftp(r, w):
            w.write(b"220 FileZilla Server 1.8\r\n")
            await w.drain()
            w.close()

        async def http(r, w):
            await r.read(100)
            w.write(b"HTTP/1.0 200 OK\r\nServer: Test\r\n\r\n<title>Synology DiskStation</title>")
            await w.drain()
            w.close()

        s1, p_ftp = await _serve(ftp)
        s2, p_http = await _serve(http)
        monkeypatch.setattr(netscan, "BANNER_PORTS", (p_ftp,))
        monkeypatch.setattr(netscan, "HTTP_PORTS", (p_http,))
        try:
            opts = ScanOptions(ports=(p_ftp, p_http, 1), timeout=1, do_ping=False, do_dns=False)
            hosts = await netscan.scan_targets([Target("127.0.0.1/32", ["manual"])], opts)
        finally:
            s1.close()
            s2.close()
        return hosts, p_ftp, p_http

    hosts, p_ftp, p_http = asyncio.run(main())
    assert len(hosts) == 1
    h = hosts[0]
    assert h.ip == "127.0.0.1" and h.alive_by == ["tcp"]
    assert h.open_ports == sorted([p_ftp, p_http])
    assert "FileZilla" in h.banners[str(p_ftp)]
    assert "Synology DiskStation" in h.banners[str(p_http)]
    assert h.kind == "NAS"


def test_closed_port_is_not_open():
    assert asyncio.run(netscan.tcp_open("127.0.0.1", 1, 0.5)) is False


# -- discovery orchestration -------------------------------------------------
def test_discover_merges_box_local_tailscale_and_manual(adb, box, monkeypatch):
    seen = {}

    async def fake_scan(targets, opts, macs, progress):
        seen["targets"] = [(t.subnet, t.sources) for t in targets]
        seen["macs"] = macs
        return [netscan.Host(ip="192.168.1.244", subnet="192.168.1.0/24", alive_by=["arp"],
                             mac=macs.get("192.168.1.244"), kind="Unknown")]

    monkeypatch.setattr(netscan, "scan_targets", fake_scan)
    res = discovery.discover(
        adb=adb, extra=["10.10.8.8/24"], use_local=True, use_tailscale=True,
        opts=ScanOptions(), max_hosts=1024,
        local_subnets=lambda: ["192.168.1.0/24", "172.16.0.0/12"],
        local_arp=lambda: {"192.168.1.5": "11:11:11:11:11:11"},
        tailscale_routes=lambda: [Target("192.168.20.0/24", ["tailscale:mumbai"])])
    assert seen["targets"] == [
        ("10.10.8.0/24", ["manual"]),
        ("192.168.1.0/24", ["box:10.0.0.2:5555", "this-pc"]),
        ("192.168.20.0/24", ["tailscale:mumbai"]),
    ]
    assert [t.subnet for t in res.skipped] == ["172.16.0.0/12"]
    assert seen["macs"]["192.168.1.244"] == "aa:bb:cc:00:02:44"  # learned by the box sweep
    assert seen["macs"]["192.168.1.5"] == "11:11:11:11:11:11"
    assert "192.168.1.77" not in seen["macs"]  # incomplete ARP entry ignored
    assert any("172.16.0.0/12" in n for n in res.notes)


def test_discover_survives_offline_box(box, adb, monkeypatch):
    box.connect_ok = False

    async def fake_scan(targets, opts, macs, progress):
        return []

    monkeypatch.setattr(netscan, "scan_targets", fake_scan)
    res = discovery.discover(adb=adb, extra=["10.1.1.0/24"], use_local=False, use_tailscale=False,
                             opts=ScanOptions(), max_hosts=1024)
    assert [t.subnet for t in res.targets] == ["10.1.1.0/24"]
    assert any("box not reachable" in n for n in res.notes)


def test_box_sweep_script_covers_all_hosts():
    s = discovery.box_sweep_script("192.168.1.0/30")
    assert "192.168.1.1 192.168.1.2;" in s and s.endswith("cat /proc/net/arp")


def _result():
    hosts = [netscan.Host(ip="192.168.1.244", subnet="192.168.1.0/24", alive_by=["tcp"],
                          open_ports=[21, 445], services=["FTP", "SMB"], mac="aa:bb:cc:00:02:44",
                          hostname="acct-pc", banners={"21": "220 <script>x</script>"},
                          kind="File share (SMB)", labels=["File share (SMB)", "FTP server"])]
    return discovery.DiscoveryResult("t0", "t1", [Target("192.168.1.0/24", ["box"])], [], hosts, ["n1"])


def test_reports_written_and_escaped(tmp_path):
    paths = report.write_all(_result(), tmp_path, "x")
    html = paths["html"].read_text(encoding="utf-8")
    assert "acct-pc" in html and "<script>x" not in html and "&lt;script&gt;" in html
    assert 'href="ftp://192.168.1.244:21/"' in html
    md = paths["md"].read_text(encoding="utf-8")
    assert "| 192.168.1.244 | File share (SMB), FTP server | acct-pc |" in md
    data = json.loads(paths["latest"].read_text(encoding="utf-8"))
    assert data["summary"] == {"FTP server": 1, "File share (SMB)": 1}
